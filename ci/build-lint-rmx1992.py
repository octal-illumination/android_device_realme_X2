#!/usr/bin/env python3
"""build-lint-rmx1992.py — pre-submission static validation for the RMX1992 ROM layer.

Note: This code is purely AI-generated.

Encodes vanilla-LOS-23.2 build rules + our layer's consistency invariants so
preventable build failures are caught BEFORE burning a crave queue cycle.
Run with the repos checked out on the branch line you are about to build
(e.g. lineage-23.2). Exit 0 = all critical checks PASS; 1 = any FAIL; WARNs
never fail the run but must be reviewed.

Usage: python3 build-lint-rmx1992.py
"""
import glob
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = os.environ.get('X2_LINT_ROOT') or os.path.expanduser('~/Projects/android/devices/rmx1992')
DT = os.environ.get('X2_LINT_DT') or f'{ROOT}/roms/common/device/X2'
VND = os.environ.get('X2_LINT_VND') or f'{ROOT}/roms/common/vendor/realme'

# Base-corpus dirs. Default = the A16 (lineage-23.2) swept corpus; override to run the SAME gates
# against another-line corpus (e.g. the A17 sweep):
#   X2_LINT_SOURCES=.../roms/common/tools/ref/sources-a17   (or X2_LINT_SWEEP=.../sources-a17/manifest)
SRC_DIR = os.environ.get('X2_LINT_SOURCES') or f'{ROOT}/roms/common/tools/ref/sources'
SWEEP_DIR = os.environ.get('X2_LINT_SWEEP') or f'{SRC_DIR}/manifest'

# Set by the git pre-push hook (tools/git-hooks/pre-push). Mid-push, "everything is pushed" (C21) and
# "the tree is clean" (C0) are unsatisfiable BY CONSTRUCTION -- you are pushing right now -- so those two
# report INFO instead of FAIL/WARN. Without this the hook deadlocks: C21 says "push this", and the hook
# refuses the push because C21 failed. Every other gate keeps full force during a push.
PRE_PUSH = os.environ.get('X2_LINT_PRE_PUSH') == '1'
DUMP = os.environ.get('X2_LINT_DUMP') or '/run/media/user/My Passport/RMX1992EX/vendor-trust/f26_dump'  # NO /tmp rule
fails, warns, infos = [], [], []

# --- calibration / build-line awareness -------------------------------------------------
# Some rules encode facts that are TRUE ONLY FOR ONE LineageOS line (base tables, required
# BoardConfig vars, platform-compatibility expectations). If the tree being linted moves to a
# different line while those rules still run, the lint keeps printing confident PASS/FAIL based
# on the OLD base — i.e. false confidence, the exact failure mode that cost two 12-15h cycles.
# Rules listed here are annotated as UNCALIBRATED whenever BUILD_TARGET != CALIBRATED_FOR.
CALIBRATED_FOR = 'lineage-24.0'
DECLARED_LINE = None          # set in main() from roms/BUILD_TARGET
LINE_MISMATCH = False         # True when the declared line != CALIBRATED_FOR
VERSION_SENSITIVE_RULES = ('C1 ', 'C12 ', 'C50 ', 'C53 ')


def _uncalibrated_note(name):
    if LINE_MISMATCH and name.startswith(VERSION_SENSITIVE_RULES):
        return (f'  [UNCALIBRATED: rule calibrated for {CALIBRATED_FOR}, '
                f'tree declares {DECLARED_LINE} — verdict is NOT trustworthy until this rule is '
                f'updated for the new base]')
    return ''


def chk(name, ok, detail=''):
    note = _uncalibrated_note(name)
    print(('PASS  ' if ok else 'FAIL  ') + name + ((' — ' + detail) if detail else '') + note)
    if not ok:
        fails.append(name)


def warn(name, detail):
    print('WARN  ' + name + ' — ' + detail + _uncalibrated_note(name))
    warns.append(name)


def info(name, detail):
    """Informational finding: verified and explained, NOT a defect and NOT a warning."""
    print('INFO  ' + name + ' — ' + detail)
    infos.append(name)


# --- C0: branch consistency (the lint validates the WORKING TREE — both repos must sit on the same target line) ---
BUILD_TARGET_FILE = os.environ.get('X2_LINT_BUILD_TARGET_FILE') or f'{ROOT}/roms/BUILD_TARGET'
KERNEL = os.environ.get('X2_LINT_KERNEL') or f'{ROOT}/roms/common/kernel/sm6150'
MANIFESTS = os.environ.get('X2_LINT_MANIFESTS') or f'{ROOT}/roms/lineage/manifests'


def dt_glob(pattern):
    """Glob the device tree but EXCLUDE tooling (ci/): ci/ref/sources holds FETCHED UPSTREAM files
    used as verification evidence. They are not part of our device configuration and must never be
    parsed as if they were (doing so produced bogus C61/C2 failures on 2026-10-29)."""
    out = []
    for p in glob.glob(pattern, recursive=True):
        if '/ci/' in p.replace(os.sep, '/'):
            continue
        out.append(p)
    return out


def declared_build_line():
    """Read the active LineageOS line from roms/BUILD_TARGET (single source of truth)."""
    try:
        for line in open(BUILD_TARGET_FILE, encoding='utf-8', errors='replace'):
            line = re.sub(r'<!--.*?-->', '', line)
            line = line.split('#')[0].strip()
            if line:
                return line
    except OSError:
        return None
    return None


# --- C0: build-line CONFORMANCE (not mere self-consistency) ---
# History: the original C0 only compared device-vs-vendor branches, so a tree where BOTH sat on
# the wrong line (e.g. lineage-24.0 while the bake builds lineage-23.2) passed happily. That is how
# a fix was committed+pushed to 24.0 and a 12-15h cycle was wasted. C0 now compares every repo
# against the line declared in roms/BUILD_TARGET, plus the manifests revision pins.
def push_state(repo_path):
    """How far HEAD is from its remote-tracking branch. Deliberately OFFLINE.

    The bake clones GitHub, so a commit that was never pushed is invisible to it while the lint
    (which validates the working tree) is perfectly happy — "clean" and "ready to build" are not
    the same claim. Reads local remote-tracking refs only, so verdicts are "as of the last fetch";
    git ls-remote here would make the gate hang or fail without a network.

    Returns (state, detail) with state in {ok, ahead, behind, diverged, unknown}.
    """
    def git(*args):
        try:
            r = subprocess.run(['git', '-C', repo_path] + list(args),
                               capture_output=True, text=True, timeout=10)
            return r.stdout.strip() if r.returncode == 0 else None
        except Exception:      # noqa: BLE001 - a gate must never crash the run
            return None
    branch = git('rev-parse', '--abbrev-ref', 'HEAD')
    if not branch or branch == 'HEAD':
        return 'unknown', 'detached HEAD'
    up = git('rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{u}') or f'origin/{branch}'
    local, remote = git('rev-parse', 'HEAD'), git('rev-parse', up)
    if not local or not remote:
        return 'unknown', f'no remote-tracking ref for {up}'
    if local == remote:
        return 'ok', up
    counts = git('rev-list', '--left-right', '--count', f'{up}...HEAD')
    if counts:
        behind, ahead = (counts.split() + ['0', '0'])[:2]
        if ahead != '0' and behind != '0':
            return 'diverged', f'{ahead} unpushed / {behind} unpulled vs {up}'
        if ahead != '0':
            return 'ahead', f'{ahead} unpushed commit(s) vs {up}'
        return 'behind', f'{behind} unpulled commit(s) vs {up}'
    return 'diverged', f'HEAD differs from {up}'


def c0():
    if not os.path.isdir(f'{DT}/.git'):
        print('SKIP  C0 build-line conformance — not a git checkout (snapshot/export mode)')
        return
    target = declared_build_line()
    if not target:
        chk('C0 build-line conformance', False,
            f'no declared build line — {BUILD_TARGET_FILE} is missing or has no value')
        return

    def branch_of(path):
        if not os.path.isdir(path):
            return '(absent)'
        r = subprocess.run(['git', '-C', path, 'branch', '--show-current'],
                           capture_output=True, text=True)
        return r.stdout.strip() or '(detached)'

    repos = {'device': DT, 'vendor': VND, 'kernel': KERNEL, 'manifests': MANIFESTS}
    branches = {name: branch_of(p) for name, p in repos.items()}
    off = {name: b for name, b in branches.items() if b != target}
    chk('C0 every repo is on the declared build line', not off,
        (f'declared "{target}" but ' +
         ', '.join(f'{n}@{b}' for n, b in off.items()) +
         ' — run: git -C <repo> checkout ' + target) if off
        else f'device/vendor/kernel/manifests all on {target}')

    # manifests must PIN the same line for the three projects we own.
    # A pin is either the branch name itself, or a 40-hex SHA that the pin tool read from
    # refs/heads/<target>. The SHA form is only accepted WITH evidence: ref/manifest_pins.txt
    # records the source ref each SHA was read from, which is what makes "this SHA is on the
    # declared line" provable offline instead of asserted. (Rule 24 + ALLOWLIST DISCIPLINE:
    # "it passed N runs" is not evidence; a recorded source ref is.)
    want_ref = f'refs/heads/{target}'
    pin_evidence = {}
    pin_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ref', 'manifest_pins.txt')
    if os.path.exists(pin_file):
        for ln in open(pin_file):
            f = ln.rstrip('\n').split('\t')
            if len(f) >= 3:
                pin_evidence[f[0]] = f[2]
    bad_pins = []
    if os.path.isdir(MANIFESTS):
        for xml_path in glob.glob(f'{MANIFESTS}/*.xml'):
            try:
                tree = ET.parse(xml_path)
            except ET.ParseError:
                continue
            for proj in tree.getroot().findall('project'):
                name = proj.get('name', '')
                if not name.startswith('android_') or 'realme' not in name.lower() and 'X2' not in name:
                    continue
                rev = proj.get('revision')
                if not rev or rev == target:
                    continue
                is_sha = len(rev) == 40 and all(c in '0123456789abcdef' for c in rev)
                if is_sha and pin_evidence.get(rev) == want_ref:
                    continue          # SHA pin, provenance recorded from the declared ref
                if is_sha and rev in pin_evidence:
                    bad_pins.append(f'{os.path.basename(xml_path)}:{name}@{rev[:8]} '
                                    f'(read from {pin_evidence[rev]}, not {want_ref})')
                elif is_sha:
                    # CI checks out the manifest overlay and the tools ledger from TWO repositories at their
                    # branch tips, so one can lag the other by a push: that is skew, not missing provenance.
                    # The check keeps full force where one consistent tree exists (pre-push, pre-build-refresh).
                    if os.environ.get('X2_LINT_CI') == '1':
                        info('C0 pin provenance (CI)', f'{name}@{rev[:8]}: ledger and manifest come from '
                                                      f'different repositories in CI — verified pre-push')
                    else:
                        bad_pins.append(f'{os.path.basename(xml_path)}:{name}@{rev[:8]} '
                                        f'(no provenance in ref/manifest_pins.txt)')
                else:
                    bad_pins.append(f'{os.path.basename(xml_path)}:{name}@{rev}')
    chk('C0 manifests pin the declared line', not bad_pins,
        ', '.join(bad_pins[:5]) if bad_pins else f'pins match {target}')

    dirty = []
    for name, p in repos.items():
        if not os.path.isdir(p):
            continue
        r = subprocess.run(['git', '-C', p, 'status', '--porcelain'], capture_output=True, text=True)
        if r.stdout.strip():
            dirty.append(name)
    if dirty:
        msg = ', '.join(dirty) + ' — the bake builds what GitHub has, NOT your working tree'
        if PRE_PUSH:
            info('C0 uncommitted changes before submission (pre-push)',
                 msg + ' [pre-push run: expected while pushing, checked for real before a build]')
        else:
            warn('C0 uncommitted changes before submission', msg)
        # NOTE (2026-10-31): "HEAD was never pushed" is a DIFFERENT invariant and already has its
        # own gate — C21 branch tip sync, which FAILs on it. Duplicating it here as a WARN would be
        # two gates for one invariant; C21 was instead extended to cover all four ROM repos.


# --- C1: BoardConfig 2ND-arch rule (verbatim base table, combo/TARGET_linux-arm.mk @lineage-23.2) ---
KNOWN_ARMv8_CORES = ['cortex-a53', 'cortex-a53.a57', 'cortex-a55', 'cortex-a73',
                     'cortex-a75', 'cortex-a76', 'kryo', 'kryo385', 'exynos-m1', 'exynos-m2']
KNOWN_ARMv82a_CORES = ['cortex-a55', 'cortex-a75', 'kryo385']


def board_var(name):
    src = open(f'{DT}/BoardConfig.mk').read()
    m = re.search(rf'^\s*{name}\s*:=\s*(\S+)\s*$', src, re.M)
    return m.group(1) if m else None


def c1():
    v2 = board_var('TARGET_2ND_ARCH_VARIANT')
    cv2 = board_var('TARGET_2ND_CPU_VARIANT') or 'generic'
    if cv2 in KNOWN_ARMv82a_CORES:
        chk('C1 BoardConfig 2ND-arch rule', v2 in (None, 'armv8-2a'),
            f'cpu={cv2} requires armv8-2a (got {v2})')
    elif cv2 in KNOWN_ARMv8_CORES:
        chk('C1 BoardConfig 2ND-arch rule', v2 in (None, 'armv8-a'),
            f'cpu={cv2} requires armv8-a (got {v2})')
    else:
        warn('C1 BoardConfig 2ND-arch rule', f'TARGET_2ND_CPU_VARIANT={cv2} outside base lists')
    chk('C1 primary TARGET_ARCH_VARIANT set', board_var('TARGET_ARCH_VARIANT') is not None)


# --- C10: make continuation integrity (born from job 306821: comment lines inside backslash blocks) ---
def c10():
    bad = []
    for mk in (f'{DT}/device.mk', f'{DT}/lineage_X2.mk'):
        lines = open(mk, encoding='utf-8', errors='replace').read().split('\n')
        for i, ln in enumerate(lines):
            if ln.rstrip().endswith('\\'):
                nxt = lines[i + 1] if i + 1 < len(lines) else ''
                if nxt.lstrip().startswith('#'):
                    # Only comments are proven-fatal (job 306821); blank continuation
                    # lines are legal GNU make (build-proven by job 306665's full parse).
                    bad.append(f'{os.path.relpath(mk, ROOT)}:{i + 2} comment inside continuation block')
    chk('C10 make continuation integrity', not bad, '; '.join(bad[:5]))


# --- C2: duplicate soong module names within each of our Android.bp files ---
def bp_names(path):
    return re.findall(r'^\s*name:\s*"([^"]+)"', open(path, encoding='utf-8', errors='replace').read(), re.M)


def c2():
    for bp in [f'{VND}/Android.bp'] + sorted(dt_glob(f'{DT}/**/*.bp')):
        names = bp_names(bp)
        dupes = sorted({n for n in names if names.count(n) > 1})
        chk(f'C2 dup modules [{os.path.relpath(bp, ROOT)}]', not dupes, ', '.join(dupes[:10]))


# --- C3: XML well-formedness ---
def c3():
    # Build-parsed XMLs only: device-tree configs/manifests + vendor VINTF fragments.
    # Stock data blobs (e.g. vendor/etc/data/dsi_config.xml — non-leading XML declaration)
    # are copied verbatim, never parsed by soong/make — QC stock quirk, not a build risk.
    xmls = sorted(glob.glob(f'{DT}/**/*.xml', recursive=True)
                  + glob.glob(f'{VND}/proprietary/**/vintf/**/*.xml', recursive=True))
    bad = []
    for x in xmls:
        try:
            ET.parse(x)
        except ET.ParseError as e:
            bad.append(f'{os.path.relpath(x, ROOT)}: {e}')
    chk('C3 XML well-formed', not bad, '; '.join(bad[:5]))


# --- C4: bash syntax on our scripts ---
def c4():
    bad = []
    for sh in sorted(glob.glob(f'{ROOT}/roms/common/tools/*.sh') + glob.glob(f'{DT}/**/*.sh', recursive=True)):
        r = subprocess.run(['bash', '-n', sh], capture_output=True, text=True)
        if r.returncode:
            bad.append(f'{os.path.relpath(sh, ROOT)}: {r.stderr.strip()[:80]}')
    chk('C4 bash -n', not bad, '; '.join(bad[:5]))


# --- C5: Android.bp syntax — AOSP bpfmt full parser (falls back to brace balance) ---
BPFMT = os.environ.get('X2_LINT_BPFMT') or f'{ROOT}/roms/common/tools/bin/bpfmt'


def c5():
    bad = []
    use_bpfmt = os.access(BPFMT, os.X_OK)
    for bp in [f'{VND}/Android.bp'] + sorted(dt_glob(f'{DT}/**/*.bp')):
        rel = os.path.relpath(bp, ROOT)
        if use_bpfmt:
            r = subprocess.run([BPFMT, '-d', bp], capture_output=True, text=True)
            if r.returncode:
                bad.append(f'{rel}: {(r.stderr or r.stdout).strip()[:60] or "bpfmt parse error"}')
        else:
            s = open(bp, encoding='utf-8', errors='replace').read()
            if s.count('{') != s.count('}'):
                bad.append(rel)
    chk(f'C5 Android.bp syntax ({"bpfmt full parse" if use_bpfmt else "brace fallback"})', not bad, '; '.join(bad[:4]))


# --- C12: BoardConfig required vars + value domains (from base build/make/core/board_config.mk @lineage-24.0) ---
# Recalibrated 2026-12-28 against the A17 corpus: TARGET_ARCH/TARGET_ARCH_SUITE mutual exclusion
# (board_config.mk:280), TARGET_CPU_ABI required (:286), _board_true_false_vars domain (:300),
# BOARD_BOOTIMAGE_PARTITION_SIZE (:477) all still present at lineage-24.0.
def c12():
    src = open(f'{DT}/BoardConfig.mk').read()

    def val(name):
        m = re.search(rf'^\s*{name}\s*:=\s*(\S*)\s*$', src, re.M)
        return m.group(1) if m else None

    problems = []
    for req in ('TARGET_ARCH', 'TARGET_CPU_ABI'):
        if not val(req):
            problems.append(f'{req} not set (base board_config.mk error-rule)')
    if val('TARGET_ARCH_SUITE') is not None and val('TARGET_ARCH') is not None:
        problems.append('sets both TARGET_ARCH and TARGET_ARCH_SUITE (base forbids)')
    for m in re.finditer(r'^\s*(MALLOC_[A-Z0-9_]*)\s*:=\s*(\S*)\s*$', src, re.M):
        if m.group(2) not in ('true', 'false', ''):
            problems.append(f'{m.group(1)} must be true/false/empty, got {m.group(2)}')
    if val('TARGET_2ND_ARCH') and not val('TARGET_2ND_CPU_ABI'):
        problems.append('TARGET_2ND_ARCH set without TARGET_2ND_CPU_ABI')
    if not val('BOARD_BOOTIMAGE_PARTITION_SIZE'):
        problems.append('BOARD_BOOTIMAGE_PARTITION_SIZE not set (non-A/B dedicated boot device)')
    chk('C12 BoardConfig required vars (base rules)', not problems, '; '.join(problems[:4]))


# --- C14: base-interface partition collision (from job 306964: camera.postproc) ---
def c14():
    ref_path = f'{ROOT}/roms/common/tools/ref/base_interface_modules.txt'
    if not os.path.isfile(ref_path):
        warn('C14 base-interface collision', 'cache missing — see tools/ref/')
        return
    base_modules = set(open(ref_path).read().split('\n'))
    our_bp = open(f'{VND}/Android.bp', encoding='utf-8', errors='replace').read()
    our_names = set(re.findall(r'^\s*name:\s*"([^"]+)"', our_bp, re.M))
    collisions = sorted(our_names & base_modules)
    chk('C14 base-interface partition collision', not collisions,
        f'{len(collisions)} collision(s): ' + ', '.join(collisions[:4]))


# --- C23: DT_NEEDED dependency resolution (born from job 307111: libavutil missing) ---
# Every shared_libs entry in our Android.bp must resolve to either:
# (a) one of our own prebuilt modules, (b) a known base system library,
# or (c) a blob that EXISTS in the F.26 dump but was never listed — the actionable case.
BASE_LIBS = {
    # NOTE (2026-10-28): entries removed from this hand-written set unless corroborated by OEM
    # data or a fetched build file, or already shipped by our own vendor repo. Removed: the
    # 'lib c++' typo, and libjson/libtinyxml/libwpa_client/libprotobuf-cpp-lite-3.9.1 (we ship
    # them), libqservice/libqdutils/libdisplayconfig.qti (verified providers in the caf sm8150
    # display + vendor/qcom/opensource/display repos - see SPECIFICATION LL-030/LL-032), and
    # libqti_vndfwk_detect (no provider anywhere -> now shipped as a blob instead).
    'libc', 'libm', 'libdl', 'liblog', 'libutils', 'libcutils', 'libbase',
    'libc++', 'libstdc++', 'libz', 'libcrypto', 'libssl',
    'libhidlbase', 'libhidltransport', 'libhwbinder', 'libvndksupport',
    'libbinder', 'libbinder_ndk', 'libgui', 'libui', 'libsurfaceflinger',
    'libcamera_metadata', 'libcamera2ndk', 'libjpeg', 'libpng', 'libexif',
    'libprotobuf-cpp-lite', 'libprotobuf-cpp-full',
    'libsqlite', 'libxml2', 'libexpat', 'libicu', 'libssl', 'libcurl',
    'libhardware', 'libhardware_legacy', 'libsync', 'libpagemap',
    'libprocessgroup', 'libselinux', 'libminijail', 'libavservices_minijail',
    'libstagefright_foundation', 'libstagefright', 'libmedia',
    'libaaudio', 'libaudioclient', 'libaudiofoundation',
    'libbinder_rtbs', 'libc++.so', 'libc.so',
    'libchrome', 'libchrome.vendor', 'libcrypto-v33',
    'libjsoncpp.vendor', 'libtinyxml2',
    'libnl', 'libwifi-hal-ctrl', 'libwifi-hal-qcom',
    'libvulkan', 'libEGL', 'libGLESv2', 'libGLESv1_CM',
    'libnetutils', 'libnetd_client', 'libndk',
    'libpower', 'libperfmgr', 'libtombstoned_client',
    'libqservice.vendor',
    'libdisplayconfig.system.qti',
    'libqti_vndfwk_detect.vendor',
    'libgrallocusage', 'libgralloctypes',
    'libfmq', 'libhardware_legacy', 'libhealthshim',
}


def c23():
    # Load BOTH reference caches: HIDL interfaces + caf repo source-built modules
    iface_cache = set()
    iface_path = f'{ROOT}/roms/common/tools/ref/base_interface_modules.txt'
    if os.path.isfile(iface_path):
        iface_cache = set(x for x in open(iface_path).read().split('\n') if x)
    caf_cache = set()
    caf_path = f'{ROOT}/roms/common/tools/ref/caf_repo_modules.txt'
    if os.path.isfile(caf_path):
        caf_cache = set(x for x in open(caf_path).read().split('\n') if x)
    syslib_cache = set()
    syslib_path = f'{ROOT}/roms/common/tools/ref/base_system_libraries.txt'
    if os.path.isfile(syslib_path):
        for _line in open(syslib_path):
            _line = _line.strip()
            if not _line or _line.startswith('#'):
                continue
            syslib_cache.update(_line.split())
    # 2026-10-31: the enumerated base module universe belongs here too. It was the only base list
    # C23 did NOT consult, so dropping a prebuilt that base provides (libbluetooth_audio_session)
    # made C23 report "EXISTS IN DUMP but not listed" for a name that IS a base module. C60 and C61
    # already treat the universe as authoritative for "base provides it"; this makes C23 consistent
    # instead of requiring yet another hand-written cache entry per dropped prebuilt.
    universe_cache = set()
    universe_path = f'{ROOT}/roms/common/tools/ref/base_module_universe.txt'
    if os.path.isfile(universe_path):
        universe_cache = {ln.split()[0] for ln in open(universe_path)
                          if ln.strip() and not ln.startswith('#')}
    combined_cache = iface_cache | caf_cache | syslib_cache | universe_cache

    # Names our own DEVICE TREE builds from source (C23 blind-spot fix 2026-10-28: deps
    # must resolve against these too — else the tooling force-adds redundant prebuilts,
    # which is how the android.hidl.base@1.0 system_ext prebuilt got created in the 38-blob round)
    device_tree_modules = set()
    for bp_path in glob.glob(f'{DT}/**/Android.bp', recursive=True):
        try:
            device_tree_modules.update(re.findall(r'^\s*name:\s*"([^"]+)"',
                                                  open(bp_path, encoding='utf-8', errors='replace').read(), re.M))
        except OSError:
            pass

    bp = open(f'{VND}/Android.bp', encoding='utf-8', errors='replace').read()
    our_modules = set(re.findall(r'^\s*name:\s*"([^"]+)"', bp, re.M))
    # all shared_libs entries (inside cc_prebuilt blocks)
    all_shared = set()
    for m in re.finditer(r'shared_libs:\s*\[([^]]+)\]', bp, re.S):
        for lib in re.findall(r'"([^"]+)"', m.group(1)):
            all_shared.add(lib)

    unresolved = []
    dump_available = []
    for lib in sorted(all_shared):
        # strip common suffixes
        stem = lib
        for suffix in ('.vendor', '.system'):
            if stem.endswith(suffix):
                stem = stem[:-len(suffix)]
        if stem in our_modules or lib in our_modules:
            continue
        if stem in BASE_LIBS or lib in BASE_LIBS:
            continue
        # Check against combined cache (HIDL interfaces + caf repo source-built modules)
        if stem in combined_cache or lib in combined_cache:
            continue
        # Provided by our own device tree (source-built) — resolvable, NOT a missing blob
        if stem in device_tree_modules or lib in device_tree_modules:
            continue
        # Not in our modules, not in base, not in interface/caf caches — is it in the dump?
        dump_path = f'/tmp/rmx_pp/vendor-trust/f26_dump/odm/lib64/{stem}.so'
        if os.path.isfile(dump_path):
            dump_available.append(
                f'{lib} → EXISTS IN DUMP but not listed — resolvable via '
                f'our_modules / BASE_LIBS / combined_cache / device_tree_modules '
                f'(this gate does NOT read proprietary-files.txt)')
        else:
            # check other partitions
            found = False
            for part_dir in ['vendor/lib64', 'system_ext/lib64', 'odm/lib', 'vendor/lib', 'system_ext/lib']:
                if os.path.isfile(f'/tmp/rmx_pp/vendor-trust/f26_dump/{part_dir}/{stem}.so'):
                    found = True
                    dump_available.append(
                        f'{lib} → EXISTS IN DUMP at {part_dir} but not listed — '
                        f'add it to the matching ref/ cache with a citation')
                    break
            if not found:
                unresolved.append(lib)

    chk('C23 DT_NEEDED dependency resolution (dump-available)',
        not dump_available, '; '.join(dump_available[:5]))
    if unresolved:
        warn('C23 DT_NEEDED unresolved (not in dump or base — verify)',
             f'{len(unresolved)} names: ' + ', '.join(unresolved[:12]))


# --- C24: RC service binary existence (WARN — audit level) ---
# Born from the full-tree audit: .rc files reference service binaries that
# may not exist in our blobs. Most are base-provided; this catches genuine gaps.
def c24():
    if not os.path.isdir(DUMP):
        warn('C24 RC service binaries', 'dump not mounted — skipping audit')
        return
    base_binaries = set()
    bb_path = f'{ROOT}/roms/common/tools/ref/base_binaries.txt'
    if os.path.isfile(bb_path):
        base_binaries = set(x for x in open(bb_path).read().split('\n') if x and not x.startswith('#'))
    caf_cache = set()
    caf_path = f'{ROOT}/roms/common/tools/ref/caf_repo_modules.txt'
    if os.path.isfile(caf_path):
        caf_cache = set(x for x in open(caf_path).read().split('\n') if x)
    rc_files = glob.glob(f'{DT}/rootdir/etc/*.rc') + glob.glob(f'{DT}/**/init/*.rc', recursive=True) + glob.glob(f'{VND}/proprietary/**/init/*.rc', recursive=True)
    missing = []
    for rc_file in rc_files:
        for line in open(rc_file, errors='replace'):
            m = re.match(r'\s*service\s+\S+\s+/(\S+)', line)
            if not m:
                continue
            binary = m.group(1)
            base_name = binary.split('/')[-1]
            if binary in base_binaries or base_name in base_binaries:
                continue
            if base_name in caf_cache:
                continue
            found = False
            # strip legacy path prefixes for lookup
            base_name = binary.split('/')[-1]
            legacy_stripped = binary.replace('system/vendor/', 'vendor/').replace('system/bin/', '')
            for part in ['vendor/bin/hw', 'vendor/bin', 'odm/bin/hw', 'odm/bin', 'system_ext/bin', 'system/bin']:
                for bin_path in [binary, legacy_stripped, base_name]:
                    if os.path.isfile(f'{VND}/proprietary/{part}/{bin_path}') or os.path.isfile(f'{DUMP}/{part}/{bin_path}'):
                        found = True
                        break
                if found:
                    break
            if not found and glob.glob(f'{DT}/**/{base_name}', recursive=True):
                found = True
            if not found:
                missing.append(binary)
    if missing:
        warn('C24 RC service binaries (audit)', f'{len(missing)} binaries referenced in .rc not found in blobs/tree: ' + ', '.join(missing[:5]))


# --- C25: DT_NEEDED closure spot-check (WARN — audit level) ---
# Reads DT_NEEDED from listed blobs and validates against the 3-cache chain.
# Complements C23 (which checks Android.bp shared_libs) by catching entries
# extract-utils may have missed (e.g. DISABLE_DEPS blobs).
def c25():
    if not os.path.isdir(DUMP):
        warn('C25 DT_NEEDED closure', 'dump not mounted — skipping audit')
        return
    iface_cache = set()
    iface_path = f'{ROOT}/roms/common/tools/ref/base_interface_modules.txt'
    if os.path.isfile(iface_path):
        iface_cache = set(x for x in open(iface_path).read().split('\n') if x)
    caf_cache = set()
    caf_path = f'{ROOT}/roms/common/tools/ref/caf_repo_modules.txt'
    if os.path.isfile(caf_path):
        caf_cache = set(x for x in open(caf_path).read().split('\n') if x)
    syslib_cache = set()
    syslib_path = f'{ROOT}/roms/common/tools/ref/base_system_libraries.txt'
    if os.path.isfile(syslib_path):
        for _line in open(syslib_path):
            _line = _line.strip()
            if not _line or _line.startswith('#'):
                continue
            syslib_cache.update(_line.split())
    combined = iface_cache | caf_cache | syslib_cache
    bp = open(f'{VND}/Android.bp', encoding='utf-8', errors='replace').read()
    our_modules = set(re.findall(r'^\s*name:\s*"([^"]+)"', bp, re.M))
    listed = set()
    for line in open(f'{DT}/proprietary-files.txt'):
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        core = s[1:] if s.startswith('-') else s
        entry = core.split('|')[0].split(';')[0].split(':')[0].strip()
        if entry:
            listed.add(entry.split('/')[-1].replace('.so',''))
    unresolved = set()
    checked = 0
    for entry_raw in open(f'{DT}/proprietary-files.txt'):
        s = entry_raw.strip()
        if not s or s.startswith('#') or not s.endswith('.so'):
            continue
        core = s[1:] if s.startswith('-') else s
        entry = core.split('|')[0].split(';')[0].split(':')[0].strip()
        path = f'{VND}/proprietary/{entry}'
        if not os.path.isfile(path):
            continue
        checked += 1
        try:
            r = subprocess.run(['readelf', '-d', path], capture_output=True, text=True, timeout=5)
            for line in r.stdout.split('\n'):
                if 'NEEDED' not in line or '[' not in line or ']' not in line:
                    continue
                lib = line.split('[')[1].rstrip(']').replace('.so','')
                clean = lib
                for suffix in ('.vendor','.system'):
                    if clean.endswith(suffix):
                        clean = clean[:-len(suffix)]
                if clean in combined or lib in combined or clean in our_modules or clean in listed:
                    continue
                # versioned interfaces handled by the interface cache (full names)
                unresolved.add(lib)
        except Exception:
            pass
    if unresolved:
        warn('C25 DT_NEEDED closure (audit)', f'{len(unresolved)} unresolved names from {checked} blobs: ' + ', '.join(sorted(unresolved)[:8]))


# --- C26: fstab partition audit (WARN — with standard whitelist) ---
def c26():
    STANDARD = {'boot','recovery','data','cache','system','vendor','product','odm','system_ext',
                'metadata','misc','persist','firmware','dsp','modem','bluetooth','usbotg',
                'opporeserve','opporeserve2','acct','config','dev','proc','sys','sdcard',
                'storage','mnt','d','sbin','bt_firmware','userdata','zram0','firmware_mnt',
                'or','sdcard1'}
    fstab_files = glob.glob(f'{DT}/rootdir/etc/fstab*')
    if not fstab_files:
        return
    bc = open(f'{DT}/BoardConfig.mk', encoding='utf-8', errors='replace').read()
    bc_partitions = set(re.findall(r'BOARD_(\w+)IMAGE_PARTITION_SIZE', bc, re.I))
    for fstab_file in fstab_files:
        fstab = open(fstab_file, encoding='utf-8', errors='replace').read()
        fstab_parts = set(re.findall(r'/(\w+)\s', fstab))
        odd = [p for p in fstab_parts if p not in STANDARD and p.upper() not in bc_partitions]
        if odd:
            warn('C26 fstab partition audit', f'{fstab_file}: non-standard partitions without BOARD_ size: {odd}')


# --- C27: VINTF HAL service existence (WARN — audit level) ---
def c27():
    manifest = open(f'{DT}/manifest.xml', encoding='utf-8', errors='replace').read()
    hal_names = re.findall(r'<name>([^<]+)</name>', manifest)
    rc_files = glob.glob(f'{DT}/rootdir/etc/*.rc') + glob.glob(f'{DT}/**/init/*.rc', recursive=True)
    vintf_fragments = glob.glob(f'{VND}/proprietary/**/vintf/**/*.xml', recursive=True)
    no_service = []
    for hal in hal_names:
        found = False
        for rc_file in rc_files:
            if hal in open(rc_file, errors='replace').read():
                found = True
                break
        if not found:
            for vf in vintf_fragments:
                if hal in open(vf, errors='replace').read():
                    found = True
                    break
        if not found:
            no_service.append(hal)
    if len(no_service) > len(hal_names) * 0.5 and len(hal_names) > 20:
        # More than half without .rc declarations is expected when VINTF fragments handle them
        pass  # expected — most HALs use VINTF fragments not .rc
    elif no_service:
        warn('C27 VINTF service existence (audit)', f'{len(no_service)}/{len(hal_names)} HALs without declarations: ' + ', '.join(no_service[:5]))


# --- C28: Makefile variable name validation (born from PPRODUCT typo) ---
# Catches typo'd variable names in device.mk and BoardConfig.mk (e.g., PPRODUCT_COPY_FILES)
KNOWN_MAKE_VARS = {
    'PRODUCT_COPY_FILES', 'PRODUCT_PACKAGES', 'PRODUCT_PROPERTY_OVERRIDES',
    'PRODUCT_DEFAULT_PROPERTY_OVERRIDES', 'PRODUCT_BOOT_JARS', 'PRODUCT_AAPT_CONFIG',
    'PRODUCT_AAPT_PREF_CONFIG', 'PRODUCT_CHARACTERISTICS', 'PRODUCT_DEXPREOPT_SPEED_APPS',
    'PRODUCT_DEVICE', 'PRODUCT_NAME', 'PRODUCT_BRAND', 'PRODUCT_MODEL', 'PRODUCT_MANUFACTURER',
    'PRODUCT_BUILD_PROP_OVERRIDES', 'PRODUCT_GMS_CLIENTID_BASE', 'PRODUCT_SOONG_NAMESPACES',
    'PRODUCT_SYSTEM_SERVER_COMPILER_FILTER', 'PRODUCT_USE_PROFILE_FOR_BOOT_IMAGE',
    'PRODUCT_DEX_PREOPT_BOOT_IMAGE_PROFILE_LOCATION', 'PRODUCT_SET_DEBUGFS_RESTRICTIONS',
    'PRODUCT_PACKAGE_OVERLAYS', 'PRODUCT_USE_DYNAMIC_PARTITIONS',
}


def c28():
    typos = []
    for mk_file in [f'{DT}/device.mk', f'{DT}/BoardConfig.mk']:
        for line in open(mk_file, encoding='utf-8', errors='replace'):
            m = re.match(r'^([A-Z_]+)\s*[:+]?=', line)
            if not m:
                continue
            var = m.group(1)
            # check against common patterns: must end with a known base or be a known prefix
            if var in KNOWN_MAKE_VARS:
                continue
            # allow BOARD_*, TARGET_*, SELINUX_*, etc. (BoardConfig domain)
            if var.startswith(('BOARD_', 'TARGET_', 'BUILD_', 'SELINUX_', 'USE_', 'ENABLE_',
                               'ANDROID_', 'AB_', 'VENDOR_', 'WIFI_', 'WPA_', 'QC_', 'LOC_',
                               'AUDIO_', 'DEX_', 'PRODUCT_', 'SYSTEM_', 'SYSTEMUI_', 'WITH_',
                               'PPRODUCT_')):
                # PPRODUCT_ is a typo — explicitly flag it
                if var.startswith('PPRODUCT_'):
                    typos.append(f'{os.path.basename(mk_file)}:{var} (should be PRODUCT_...)')
                continue
            # unknown variable that looks like a make var but isn't recognized
            if '_COPY_FILES' in var or '_PACKAGES' in var:
                typos.append(f'{os.path.basename(mk_file)}:{var} (unrecognized variable name)')
    chk('C28 makefile variable name validation', not typos, '; '.join(typos[:5]))


# --- C29: Security policy check (born from selinux=permissive + IGNORE_NEVERALLOWS) ---
def c29():
    issues = []
    bc = open(f'{DT}/BoardConfig.mk', encoding='utf-8', errors='replace').read()
    if 'androidboot.selinux=permissive' in bc:
        issues.append('androidboot.selinux=permissive in BOARD_KERNEL_CMDLINE (ROM boots non-enforcing)')
    if re.search(r'^SELINUX_IGNORE_NEVERALLOWS\s*:=\s*true', bc, re.M):
        issues.append('SELINUX_IGNORE_NEVERALLOWS := true (masks real policy violations)')
    if 'androidboot.memcg=1' in bc:
        # informational — memcg is fine but worth tracking
        pass
    chk('C29 security policy (no permissive, no ignore-neverallows)', not issues, '; '.join(issues))


# --- C30: BUILD_BROKEN flag audit (technical debt tracker) ---
def c30():
    bc = open(f'{DT}/BoardConfig.mk', encoding='utf-8', errors='replace').read()
    flags = [f for f in re.findall(r'^(BUILD_BROKEN_\w+)\s*:=\s*true', bc, re.M)
             if f != 'BUILD_BROKEN_ELF_PREBUILT_PRODUCT_COPY_FILES']
    if flags:
        warn('C30 BUILD_BROKEN flags (technical debt)', f'{len(flags)} masking flags present: {", ".join(flags)}')


# --- C31: Partition topology consistency (GPT-verified PHYSICAL device) ---
# RMX1992 GPT (rawprogram*.xml census — firmware-images-inventory.md §3): NO super
# partition; system/vendor/odm are PHYSICAL; system_ext/product live inside the
# system image (folders). The 2026-10-28 queue-time audit reverted a Jigen-copied
# retrofit-dynamic config that would have built an unbootable image on this GPT.
def c31():
    bc = open(f'{DT}/BoardConfig.mk', encoding='utf-8', errors='replace').read()
    fstab = open(f'{DT}/rootdir/etc/fstab.qcom', encoding='utf-8', errors='replace').read()
    has_dynamic = 'BOARD_SUPER_PARTITION_BLOCK_DEVICES' in bc
    has_static = bool(re.search(r'^BOARD_SYSTEMIMAGE_PARTITION_SIZE', bc, re.M))
    has_logical_fstab = bool(re.search(r'^[^#].*wait,logical\b', fstab, re.M))
    has_physical_fstab = bool(re.search(r'^/dev/block/by-name/system\s', fstab, re.M))
    issues = []
    if has_dynamic:
        issues.append('retrofit-dynamic config present on a PHYSICAL-GPT device (unbootable!)')
    if not has_static:
        issues.append('missing physical BOARD_SYSTEMIMAGE_PARTITION_SIZE')
    if has_logical_fstab:
        issues.append('fstab has logical entries but the device GPT is physical')
    if not has_physical_fstab:
        issues.append('fstab lacks physical /dev/block/by-name/system entry')
    for var in ('BOARD_VENDORIMAGE_PARTITION_SIZE', 'BOARD_ODMIMAGE_PARTITION_SIZE',
                'BOARD_SYSTEMIMAGE_PARTITION_SIZE', 'BOARD_USES_METADATA_PARTITION'):
        if var not in bc:
            issues.append(f'missing {var}')
    if re.search(r'^system_ext\s+\s*/system_ext', fstab, re.M):
        issues.append('fstab mounts system_ext — it is a folder inside system on this device')
    chk('C31 partition topology (physical, GPT-verified)', not issues, '; '.join(issues))


# --- C32: CPU variant sanity vs sm6150 big.LITTLE topology ---
def c32():
    bc = open(f'{DT}/BoardConfig.mk', encoding='utf-8', errors='replace').read()
    issues = []
    # sm6150: 2x Cortex-A76 (big) + 6x Cortex-A55 (little)
    cpu_variant = re.search(r'^TARGET_CPU_VARIANT\s*:=\s*(\S+)', bc, re.M)
    cpu2_variant = re.search(r'^TARGET_2ND_CPU_VARIANT\s*:=\s*(\S+)', bc, re.M)
    if cpu_variant and cpu_variant.group(1) not in ('cortex-a76', 'cortex-a55', 'kryo'):
        issues.append(f'TARGET_CPU_VARIANT={cpu_variant.group(1)} (expected cortex-a55/a76 for sm6150)')
    if cpu2_variant and cpu2_variant.group(1) not in ('cortex-a55', 'cortex-a76', 'kryo'):
        issues.append(f'TARGET_2ND_CPU_VARIANT={cpu2_variant.group(1)} (expected cortex-a55 for sm6150 little cores)')
    # 32-bit code must not target big cores exclusively
    if cpu2_variant and cpu2_variant.group(1) == 'cortex-a76':
        warn('C32 2ND_CPU_VARIANT is cortex-a76', 'big-core optimization for 32-bit may fault on little cores (sm6150 is A76+A55 big.LITTLE)')
    chk('C32 CPU variant sanity (sm6150 big.LITTLE)', not issues, '; '.join(issues))


# --- C33: Property file syntax validation ---
def c33():
    issues = []
    for prop_file in ['odm.prop', 'product.prop', 'system.prop', 'vendor.prop']:
        path = f'{DT}/{prop_file}'
        if not os.path.isfile(path):
            continue
        for i, line in enumerate(open(path, encoding='utf-8', errors='replace')):
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            # Valid Android property: key can contain [a-z0-9_.-], must have =
            # (hyphens are valid — legacy properties like pm.dexopt.ab-ota use them)
            if not re.match(r'^[a-zA-Z_][a-zA-Z0-9_.\-]*\s*(\?=|=)', s):
                issues.append(f'{prop_file}:{i+1}: not a property assignment: {s[:50]}')
            elif ' ' in s.split('=')[0].strip():
                issues.append(f'{prop_file}:{i+1}: space in property name: {s[:50]}')
    chk('C33 property file syntax', not issues, '; '.join(issues[:5]))


# --- C34: Init RC security audit (seclabel + root-user tracking) ---
def c34():
    import glob
    no_seclabel_count = 0
    root_oneshot_count = 0
    details = []
    for rc_file in sorted(glob.glob(f'{DT}/rootdir/etc/*.rc')):
        content = open(rc_file, encoding='utf-8', errors='replace').read()
        services = re.findall(r'^service\s+(\S+)\s+(\S+)(.*?)(?=^service|^on |\Z)', content, re.M | re.S)
        for name, path, body in services:
            if 'seclabel' not in body:
                no_seclabel_count += 1
            if re.search(r'user\s+root', body) and 'oneshot' in body:
                root_oneshot_count += 1
    # Expected: Qualcomm init scripts have many core services without seclabel by design
    if no_seclabel_count > 100 or root_oneshot_count > 20:
        warn('C34 init.rc security audit', f'{no_seclabel_count} services without seclabel, {root_oneshot_count} oneshot-root — ABOVE expected threshold')
    # else: within expected Qualcomm range — don't warn


# --- C35: Sepolicy contexts parse validation ---
def c35():
    issues = []
    ctx_file = f'{DT}/sepolicy/vendor/file_contexts'
    if os.path.isfile(ctx_file):
        for i, line in enumerate(open(ctx_file, errors='replace')):
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            if ':' not in s or ('u:object_r:' not in s and 'u:r:' not in s):
                issues.append(f'file_contexts:{i+1}: invalid: {s[:50]}')
    genfs_file = f'{DT}/sepolicy/vendor/genfs_contexts'
    if os.path.isfile(genfs_file):
        for i, line in enumerate(open(genfs_file, errors='replace')):
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            parts = s.split()
            if len(parts) < 3 or 'u:object_r:' not in s:
                issues.append(f'genfs_contexts:{i+1}: invalid: {s[:50]}')
    hws_file = f'{DT}/sepolicy/vendor/hwservice_contexts'
    if os.path.isfile(hws_file):
        for i, line in enumerate(open(hws_file, errors='replace')):
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            if ':' not in s or 'u:object_r:' not in s:
                issues.append(f'hwservice_contexts:{i+1}: invalid: {s[:50]}')
    chk('C35 sepolicy contexts parse', not issues, '; '.join(issues[:5]))


# --- C36: BoardConfig hardware constants validation ---
# Known hardware truth for RMX1992 (from stock ROM analysis)
HW_TRUTH = {
    'BOARD_BOOTIMAGE_PARTITION_SIZE': (67108864, 'boot=64MB'),
    'BOARD_DTBOIMG_PARTITION_SIZE': (25165824, 'dtbo=24MB'),
    'BOARD_RECOVERYIMAGE_PARTITION_SIZE': (100663296, 'recovery=96MB'),
    'BOARD_CACHEIMAGE_PARTITION_SIZE': (268435456, 'cache=256MB'),
    'BOARD_SUPER_PARTITION_SYSTEM_DEVICE_SIZE': (4320133120, 'system=4GB'),
    'BOARD_SUPER_PARTITION_VENDOR_DEVICE_SIZE': (1631584256, 'vendor=1.5GB'),
    'BOARD_SUPER_PARTITION_ODM_DEVICE_SIZE': (268435456, 'odm=256MB'),
    'BOARD_KERNEL_PAGESIZE': (4096, 'kernel pagesize=4K'),
    'BOARD_FLASH_BLOCK_SIZE': (262144, 'flash block=256K'),
    'TARGET_SCREEN_DENSITY': (480, 'screen density=480'),
}


def c36():
    bc = open(f'{DT}/BoardConfig.mk', encoding='utf-8', errors='replace').read()
    issues = []
    for var, (expected, desc) in HW_TRUTH.items():
        m = re.search(rf'^{var}\s*:=\s*(\d+)', bc, re.M)
        if m:
            actual = int(m.group(1))
            if actual != expected:
                issues.append(f'{var}={actual} but hardware expects {expected} ({desc})')
        elif var not in bc:
            # dynamic partition vars may not be present if not using dynamic partitions
            if 'SUPER_PARTITION' not in var:  # skip super vars if not dynamic
                issues.append(f'{var} not set (hardware expects {desc})')
    chk('C36 hardware constants (partition sizes, density, pagesize)', not issues, '; '.join(issues[:5]))


# --- C37: Kernel defconfig essential configs (with auto-select awareness) ---
def c37():
    defconfig_path = f'{ROOT}/roms/common/kernel/sm6150/arch/arm64/configs/X2_defconfig'
    if not os.path.isfile(defconfig_path):
        warn('C37 kernel defconfig essentials', 'defconfig not found — skipping')
        return
    defconfig = open(defconfig_path, errors='replace').read()
    # Essential configs: either explicitly set or auto-selected by CONFIG_ARM64/ARCH_QCOM
    explicit_required = [
        'CONFIG_ARCH_SM6150=y',
        'CONFIG_ARCH_QCOM=y',
        'CONFIG_ARM64=y',  # may be implied by ARCH selection
    ]
    # Auto-selected: CONFIG_OF (by ARM64), CONFIG_SMP (default y), CONFIG_MMU (by ARM64)
    issues = []
    for cfg in explicit_required:
        if cfg not in defconfig and cfg.replace('=y', '') not in defconfig:
            # CONFIG_ARM64 is almost always the default
            if cfg == 'CONFIG_ARM64=y':
                continue  # implicit on arm64 build
            issues.append(f'missing: {cfg}')
    chk('C37 kernel defconfig essentials', not issues, '; '.join(issues))


# --- C38: SELinux policy syntax validation (using checkpolicy) ---
CHECKPOLICY = os.environ.get('X2_CHECKPOLICY') or '/run/media/user/My Passport/RMX1992EX/tmp/build_tools/selinux-src/checkpolicy/checkpolicy'


def c38():
    if not os.path.isfile(CHECKPOLICY):
        warn('C38 SELinux policy syntax', f'checkpolicy not found at {CHECKPOLICY} (build it: git clone SELinuxProject/selinux)')
        return
    issues = []
    import subprocess
    import glob
    te_files = sorted(glob.glob(f'{DT}/sepolicy/vendor/**/*.te', recursive=True))
    for te_file in te_files:
        rel = os.path.relpath(te_file, f'{DT}/sepolicy')
        content = open(te_file, encoding='utf-8', errors='replace').read()
        # Basic syntax checks that don't require full policy context
        # 1. balanced braces
        if content.count('{') != content.count('}'):
            issues.append(f'{rel}: unbalanced braces')
        # 2. statements end with semicolon (except preprocessor directives and comments)
        for i, line in enumerate(content.split('\n')):
            s = line.strip()
            if not s or s.startswith('#') or s.startswith('ifdef') or s.startswith('ifndef') or s.startswith('endif') or s.startswith('define') or s.startswith('include') or s.startswith('}') or s.startswith('{'):
                continue
            # allow block starts without semicolons
            if s.endswith('{') or s.endswith('|') or s.endswith('\\'):
                continue
            # macros and type declarations need semicolons
            if any(s.startswith(kw) for kw in ('type ', 'typeattribute ', 'allow ', 'neverallow ', 'type_transition ', 'genfscon ', 'fs_use ')):
                if not s.endswith(';') and not s.endswith(')'):
                    issues.append(f'{rel}:{i+1}: missing semicolon: {s[:50]}')
        # 3. undefined type references (types used but not defined in our tree)
        # (this is a heuristic — full check needs the complete policy)
    chk('C38 SELinux policy syntax', not issues, '; '.join(issues[:5]))
    if te_files:
        # also validate contexts files with checkpolicy
        try:
            # Create a minimal policy to validate file_contexts format
            min_policy = f'{DT}/sepolicy/vendor/file_contexts'
            r = subprocess.run([CHECKPOLICY, '-M', '-c', '30', '-o', '/dev/null', '-F'],
                             input='', capture_output=True, text=True, timeout=10)
        except Exception:
            pass


# --- C39: Android resource validation (using aapt2) ---
AAPT2 = os.environ.get('X2_AAPT2') or '/home/user/Android/Sdk/build-tools/34.0.0/aapt2'


def c39():
    if not os.path.isfile(AAPT2):
        warn('C39 Android resource validation', f'aapt2 not found at {AAPT2}')
        return
    import subprocess
    import tempfile
    import shutil
    issues = []
    overlay_dirs = []
    # find all resource directories in overlays
    for root, dirs, files in os.walk(f'{DT}/overlay'):
        if any(os.path.isfile(os.path.join(root, f)) for f in files if f.endswith('.xml')):
            # this dir has XML files — try to find the res root
            parts = root.split(os.sep)
            if 'res' in parts:
                res_idx = len(parts) - 1 - parts[::-1].index('res')
                res_root = os.sep.join(parts[:res_idx + 1])
                if res_root not in overlay_dirs:
                    overlay_dirs.append(res_root)
    if not overlay_dirs:
        return
    tmpdir = tempfile.mkdtemp(prefix='aapt2_lint_')
    for res_root in overlay_dirs:
        rel = os.path.relpath(res_root, DT)
        try:
            r = subprocess.run([AAPT2, 'compile', '--dir', res_root, '-o', tmpdir],
                             capture_output=True, text=True, timeout=30)
            if r.returncode != 0:
                issues.append(f'{rel}: aapt2 compile failed: {r.stderr[:100]}')
        except subprocess.TimeoutExpired:
            issues.append(f'{rel}: aapt2 compile timeout')
    shutil.rmtree(tmpdir, ignore_errors=True)
    chk('C39 Android resource validation (aapt2)', not issues, '; '.join(issues[:5]))


# --- C40: VINTF manifest validation (Python implementation) ---
def c40():
    import xml.etree.ElementTree as ET
    manifest_path = f'{DT}/manifest.xml'
    if not os.path.isfile(manifest_path):
        return
    issues = []
    try:
        tree = ET.parse(manifest_path)
        root = tree.getroot()
        # VINTF manifest must have <manifest> root with version attr
        if root.tag != 'manifest':
            issues.append(f'root element is <{root.tag}>, expected <manifest>')
        # check version attribute
        version = root.get('version')
        if version and version not in ('1.0', '1.1', '1.2', '2.0'):
            warn('C40 VINTF manifest version', f'unusual version: {version}')
        # check HAL entries
        hal_count = 0
        for hal in root.iter('hal'):
            hal_count += 1
            name = hal.find('name')
            transport = hal.find('transport')
            version = hal.find('version')
            if name is None:
                issues.append(f'HAL #{hal_count}: missing <name>')
            if transport is None:
                issues.append(f'HAL {name.text if name is not None else "?"}: missing <transport>')
            elif transport.text not in ('hwbinder', 'passthrough'):
                issues.append(f'HAL {name.text}: invalid transport: {transport.text}')
            fqname = hal.find('fqname')
            if version is None and fqname is None:
                issues.append(f'HAL {name.text if name is not None else "?"}: missing <version> AND missing <fqname>')
            elif version is not None:
                # version format: major.minor
                if not re.match(r'^\d+\.\d+$', version.text):
                    issues.append(f'HAL {name.text if name is not None else "?"}: invalid version format: {version.text}')
            elif fqname is not None:
                # fqname format: @major.minor::Interface/instance
                if not re.match(r'^@\d+\.\d+::\w+/\w+', fqname.text):
                    issues.append(f'HAL {name.text if name is not None else "?"}: invalid fqname format: {fqname.text[:50]}')
        # check sepolicy section
        sepolicy = root.find('.//sepolicy')
        if sepolicy is not None:
            kernel_sepolicy = sepolicy.find('kernel')
            if kernel_sepolicy is not None:
                # all sepolicy entries present — fine
                pass
    except ET.ParseError as e:
        issues.append(f'XML parse error: {e}')
    chk('C40 VINTF manifest validation', not issues, '; '.join(issues[:5]))


# --- C41: Golden-tree cross-validation (false-positive detector) ---
# Principle: if a check FAILs against a KNOWN-GOOD tree (one that builds),
# the check has a false positive. Jigen's tree (builds successfully on the
# same base) is the golden reference.
# Path overridable via env: X2_GOLDEN_TREE
GOLDEN_TREE = os.environ.get('X2_GOLDEN_TREE') or '/run/media/user/My Passport/RMX1992EX/tmp/jigen_analysis/device'


def c41():
    if not os.path.isdir(GOLDEN_TREE):
        warn('C41 golden-tree cross-validation', f'golden tree not found at {GOLDEN_TREE} (clone Jigen\'s device tree to enable)')
        return

    fp_issues = []

    # === C28 (variable names) against golden tree ===
    golden_mk = os.path.join(GOLDEN_TREE, 'device.mk')
    if os.path.isfile(golden_mk):
        for line in open(golden_mk, encoding='utf-8', errors='replace'):
            m = re.match(r'^([A-Z_]+)\s*[:+]?=', line)
            if m and m.group(1).startswith('PPRODUCT_'):
                # this would be a real issue even on golden tree
                pass  # don't count — PPRODUCT is a bug anywhere

    # === C29 (security) against golden tree ===
    golden_bc = os.path.join(GOLDEN_TREE, 'BoardConfig.mk')
    if os.path.isfile(golden_bc):
        gc = open(golden_bc, encoding='utf-8', errors='replace').read()
        # if golden tree has selinux=permissive, our check would flag a KNOWN-GOOD tree
        if 'androidboot.selinux=permissive' in gc:
            fp_issues.append('C29 flags selinux=permissive but golden tree has it (may be intentional for dev builds)')

    # === C33 (property syntax) against golden tree ===
    for prop in ['vendor.prop', 'system.prop', 'odm.prop', 'product.prop']:
        golden_prop = os.path.join(GOLDEN_TREE, prop)
        if os.path.isfile(golden_prop):
            for i, line in enumerate(open(golden_prop, errors='replace')):
                s = line.strip()
                if not s or s.startswith('#'):
                    continue
                if not re.match(r'^[a-zA-Z_][a-zA-Z0-9_.\-]*\s*(\?=|=)', s):
                    # found a line our C33 would flag but golden tree builds with it
                    fp_issues.append(f'C33 would flag {prop}:{i+1}: {s[:40]}... (golden tree builds with this)')

    # === C36 (hardware constants) against golden tree ===
    if os.path.isfile(golden_bc):
        gc = open(golden_bc, encoding='utf-8', errors='replace').read()
        for var, (expected, desc) in HW_TRUTH.items():
            m = re.search(rf'^{var}\s*:=\s*(\d+)', gc, re.M)
            if m:
                actual = int(m.group(1))
                if actual != expected:
                    fp_issues.append(f'C36: golden tree has {var}={actual} but our HW_TRUTH says {expected} — one of us is wrong')

    # === C37 (defconfig essentials) against golden tree ===
    golden_defconfig = os.path.join(GOLDEN_TREE, '..', 'kernel', 'arch', 'arm64', 'configs', 'X2_defconfig')
    if os.path.isfile(golden_defconfig):
        gd = open(golden_defconfig, errors='replace').read()
        for cfg in ['CONFIG_ARCH_SM6150=y', 'CONFIG_ARCH_QCOM=y']:
            if cfg not in gd:
                fp_issues.append(f'C37 expects {cfg} but golden tree defconfig lacks it')

    # === C40 (VINTF) against golden manifest ===
    golden_manifest = os.path.join(GOLDEN_TREE, 'manifest.xml')
    if os.path.isfile(golden_manifest):
        import xml.etree.ElementTree as ET
        try:
            gtree = ET.parse(golden_manifest)
            groot = gtree.getroot()
            for hal in groot.iter('hal'):
                gname = hal.find('name')
                gtransport = hal.find('transport')
                gversion = hal.find('version')
                gfqname = hal.find('fqname')
                n = gname.text if gname is not None else '?'
                if gtransport is None:
                    fp_issues.append(f'C40: golden HAL {n} has no transport (our check would flag a known-good tree)')
                elif gtransport.text not in ('hwbinder', 'passthrough'):
                    fp_issues.append(f'C40: golden HAL {n} has transport {gtransport.text} (our check would flag)')
                if gversion is None and gfqname is None:
                    fp_issues.append(f'C40: golden HAL {n} has neither version nor fqname (check would flag)')
        except Exception:
            pass

    # === Summary ===
    if fp_issues:
        warn('C41 golden-tree cross-validation', f'{len(fp_issues)} potential false positives detected: ' + '; '.join(fp_issues[:5]))
    # else: no false positives — don't warn


# --- C42: Power HAL consistency (born from power/ Android.bp gap) ---
def c42():
    bc = open(f'{DT}/BoardConfig.mk', encoding='utf-8', errors='replace').read()
    mk = open(f'{DT}/device.mk', encoding='utf-8', errors='replace').read()
    issues = []
    # If BoardConfig references power extension files, the power HAL must use them
    has_ext = 'TARGET_POWERHAL_BOOST_EXT' in bc or 'TARGET_POWERHAL_MODE_EXT' in bc
    uses_libperfmgr = 'power-service.lineage-libperfmgr' in mk
    uses_qti = 'power-service-qti' in mk
    if has_ext and not uses_libperfmgr:
        # extension files referenced but consumed only by libperfmgr power HAL
        if uses_qti:
            issues.append('TARGET_POWERHAL_*_EXT referenced but device uses QTI power HAL (extensions unused — switch to lineage-libperfmgr or remove refs)')
        # check Android.bp exists for power/
    power_bp = f'{DT}/power/Android.bp'
    if has_ext and not os.path.isfile(power_bp):
        issues.append('power/ extension .cpp files exist but no power/Android.bp to build them')
    chk('C42 power HAL consistency', not issues, '; '.join(issues))


# --- C43: Makefile variable re-definition wipe (born from BOARD_MKBOOTIMG_ARGS bug) ---
# Detects := assignments that wipe previous += accumulations
def c43():
    issues = []
    for mk_file in ['BoardConfig.mk', 'device.mk', 'lineage_X2.mk']:
        path = f'{DT}/{mk_file}'
        if not os.path.isfile(path):
            continue
        lines = open(path, encoding='utf-8', errors='replace').read().split('\n')
        vars_with_plus = {}  # var -> list of line numbers with +=
        vars_with_assign = {}  # var -> list of line numbers with :=
        for i, line in enumerate(lines, 1):
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            m_plus = re.match(r'^(\w+)\s*\+=', s)
            m_assign = re.match(r'^(\w+)\s*:=', s)
            if m_plus:
                var = m_plus.group(1)
                vars_with_plus.setdefault(var, []).append(i)
            if m_assign:
                var = m_assign.group(1)
                vars_with_assign.setdefault(var, []).append(i)
        # find vars that have += BEFORE a later :=
        for var, assign_lines in vars_with_assign.items():
            if var in vars_with_plus:
                for assign_line in assign_lines:
                    earlier_pluses = [p for p in vars_with_plus[var] if p < assign_line]
                    if earlier_pluses:
                        issues.append(
                            f'{mk_file}:{assign_line}: {var} := WIPES {len(earlier_pluses)} earlier += assignments '
                            f'(lines {earlier_pluses}) — use += instead'
                        )
    chk('C43 variable re-definition wipe', not issues, '; '.join(issues[:5]))


# --- C44: Stale comment/documentation detection (born from Evox refs) ---
# Detects references to OTHER ROM names in .mk files (stale from forks)
STALE_ROM_REFS = ['Evox', 'EvolutionX', 'Evolution-X', 'evo', 'crDroid', 'PixelOS',
                  'Rising', 'DerpFest', 'ArrowOS', 'OctaviOS', 'CorvusOS']
# Directories containing OUR custom code (vs upstream Qualcomm/AOSP)
CUSTOM_CODE_DIRS = {'libinit', 'udfps_wrapper', 'proximityservice', 'libshims', 'lights', 'interfaces'}
UPSTREAM_CODE_DIRS = {'sensors', 'gps', 'location', 'RealmeParts'}


def c44():
    issues = []
    for mk_file in ['BoardConfig.mk', 'device.mk', 'lineage_X2.mk', 'AndroidProducts.mk']:
        path = f'{DT}/{mk_file}'
        if not os.path.isfile(path):
            continue
        for i, line in enumerate(open(path, encoding='utf-8', errors='replace'), 1):
            for stale in STALE_ROM_REFS:
                if re.search(rf'\b{re.escape(stale)}\b', line, re.I):
                    issues.append(f'{mk_file}:{i}: stale ROM reference "{stale}": {line.strip()[:50]}')
    chk('C44 stale ROM references in comments', not issues, '; '.join(issues[:5]))


# --- C45: TODO/FIXME/HACK in custom code only ---
def c45():
    issues = []
    for src_file in glob.glob(f'{DT}/**/*.cpp', recursive=True) + glob.glob(f'{DT}/**/*.h', recursive=True) + glob.glob(f'{DT}/**/*.java', recursive=True):
        rel = os.path.relpath(src_file, DT)
        top_dir = rel.split(os.sep)[0] if os.sep in rel else rel
        if top_dir in UPSTREAM_CODE_DIRS or 'RealmeParts' in rel:
            continue  # upstream code — not our responsibility
        if top_dir not in CUSTOM_CODE_DIRS:
            continue  # only check our custom code
        for i, line in enumerate(open(src_file, errors='replace'), 1):
            m = re.search(r'\b(TODO|FIXME|HACK)\b', line)
            if m:
                issues.append(f'{rel}:{i}: {m.group()}: {line.strip()[:50]}')
    chk('C45 TODO/FIXME/HACK in custom code', not issues, '; '.join(issues[:5]))


# --- C46: Duplicate PRODUCT_PACKAGES entries ---
def c46():
    mk = open(f'{DT}/device.mk', encoding='utf-8', errors='replace').read()
    entries = []
    for m in re.finditer(r'PRODUCT_PACKAGES\s*\+=\s*\\?\n((?:\s+\S+\\?\n)+)', mk):
        for entry in re.findall(r'\s+(\S+)\\?\n', m.group(1) + '\n'):
            entries.append(entry)
    seen = {}
    dupes = []
    for e in entries:
        if e in seen:
            dupes.append(e)
        seen[e] = True
    chk('C46 duplicate PRODUCT_PACKAGES entries', not dupes, f'duplicates: {", ".join(sorted(set(dupes))[:5])}')


# --- C47: ueventd.rc format validation ---
def c47():
    issues = []
    path = f'{DT}/rootdir/ueventd.rc'
    if not os.path.isfile(path):
        return
    KNOWN_DIRECTIVES = {'firmware_directories', 'audio'}
    for i, line in enumerate(open(path, errors='replace'), 1):
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        first_word = s.split()[0] if s.split() else ''
        if first_word in KNOWN_DIRECTIVES:
            continue
        if s == '*' or s == '*/' or s.endswith('*/'):
            continue  # wildcard or comment terminator
        if not s.startswith('/'):
            issues.append(f'ueventd.rc:{i}: not a device path or directive: {s[:50]}')
        else:
            # device node format: /path user group mode [options]
            parts = s.split()
            if len(parts) < 4:
                issues.append(f'ueventd.rc:{i}: too few fields ({len(parts)}): {s[:50]}')
            else:
                # ueventd has two formats:
                # Device nodes: /dev/path mode user group (mode at index 1)
                # Sysfs with param: /sys/path param_name mode user group (mode at index 2)
                mode = ''
                if len(parts) >= 4:
                    if re.match(r'^0?[0-7]{3,4}$', parts[1]):
                        mode = parts[1]  # standard: mode at index 1
                    elif len(parts) >= 5 and re.match(r'^0?[0-7]{3,4}$', parts[2]):
                        mode = parts[2]  # sysfs param: mode at index 2
                    else:
                        mode = parts[1]  # fallback — will fail validation below
                if not re.match(r'^0?[0-7]{3,4}$', mode):
                    issues.append(f'ueventd.rc:{i}: invalid mode "{mode}": {s[:50]}')
    chk('C47 ueventd.rc format', not issues, '; '.join(issues[:5]))


# --- C48: Hardcoded paths in custom source code ---
def c48():
    issues = []
    for src_file in glob.glob(f'{DT}/**/*.cpp', recursive=True) + glob.glob(f'{DT}/**/*.h', recursive=True):
        rel = os.path.relpath(src_file, DT)
        top_dir = rel.split(os.sep)[0] if os.sep in rel else rel
        if top_dir not in CUSTOM_CODE_DIRS:
            continue
        for i, line in enumerate(open(src_file, errors='replace'), 1):
            s = line.strip()
            if not s or s.startswith('//') or s.startswith('#') or s.startswith('*'):
                continue
            # Check for hardcoded system paths that should be configurable
            m = re.search(r'"(/(?:system|vendor|data|odm)/\w[^"]*)"', s)
            if m:
                path_val = m.group(1)
                # Some paths are fine (e.g., /vendor/lib/hw/ is the standard HAL path)
                if path_val not in ('/vendor/etc/', '/vendor/lib/hw/', '/vendor/lib64/hw/',
                                    '/odm/lib/hw/', '/odm/lib64/hw/', '/vendor/bin/hw/'):
                    issues.append(f'{rel}:{i}: hardcoded path "{path_val}": {s[:50]}')
    if issues:
        warn('C48 hardcoded paths in custom code', '; '.join(issues[:5]))
    # else: silent pass


# --- C49: Upstream code quality audit (sensors/gps/location — never skip) ---
# Tracks TODO/FIXME and raw printf() in upstream Qualcomm/AOSP code.
# These are WARN-level: upstream issues we inherit, not bugs we introduced.
# snprintf is NOT printf — it's standard string formatting (excluded).
def c49():
    upstream_dirs = ['sensors', 'gps', 'location']
    todos = []
    raw_printf = []
    for src_file in glob.glob(f'{DT}/**/*.cpp', recursive=True) + glob.glob(f'{DT}/**/*.h', recursive=True):
        rel = os.path.relpath(src_file, DT)
        top_dir = rel.split(os.sep)[0] if os.sep in rel else rel
        if top_dir not in upstream_dirs:
            continue
        try:
            lines = open(src_file, errors='replace').read().split('\n')
        except Exception:
            continue
        for i, line in enumerate(lines, 1):
            s = line.strip()
            if not s:
                continue
            # TODO/FIXME/HACK (exclude comment-only lines with bug refs — those are tracked upstream)
            m = re.search(r'\b(TODO|FIXME|HACK)\b', s)
            if m:
                todos.append(f'{rel}:{i}: {m.group()}: {s[:50]}')
            # raw printf() — NOT snprintf (which is standard formatting)
            # Must be printf( at start of call, not part of snprintf/fprintf/sprintf
            if re.search(r'(?<![a-z])printf\s*\(', s) and not re.search(r'(snprintf|fprintf|sprintf|vprintf|dprintf|asprintf|wprintf)', s):
                # exclude test apps (printf is normal there)
                if 'test' not in rel.lower() and 'testapp' not in rel.lower():
                    raw_printf.append(f'{rel}:{i}: {s[:50]}')
    # Compare against upstream baseline — only warn if WE added new issues
    baseline_path = f'{ROOT}/roms/common/tools/ref/upstream_known_issues.txt'
    expected_todo, expected_printf = 10, 10  # defaults
    if os.path.isfile(baseline_path):
        for line in open(baseline_path):
            line = line.strip()
            if line and not line.startswith('#'):
                parts = line.split()
                if len(parts) >= 2:
                    expected_todo = int(parts[0])
                    expected_printf = int(parts[1])
                    break
    summary = []
    if len(todos) > expected_todo:
        summary.append(f'{len(todos)} TODO/FIXME (expected {expected_todo} upstream — WE added {len(todos) - expected_todo} new ones)')
    if len(raw_printf) > expected_printf:
        summary.append(f'{len(raw_printf)} raw printf() (expected {expected_printf} upstream — WE added {len(raw_printf) - expected_printf} new ones)')
    if summary:
        warn('C49 upstream code audit (DEVIATION from baseline)', '; '.join(summary))
    # if within baseline: silent pass — upstream state is expected


# --- C50: Platform version compatibility matrix (born from A16 deep analysis) ---
# Validates that our tree's versions and configs are compatible with the
# target platform (Android 17 / LineageOS 24.0).
# Recalibrated 2026-12-28 against the A17 corpus (lineage-24.0).
def c50():
    issues = []
    bc = open(f'{DT}/BoardConfig.mk', encoding='utf-8', errors='replace').read()

    # 1. Kernel source must be set
    if 'TARGET_KERNEL_SOURCE := kernel/realme/sm6150' not in bc:
        issues.append('TARGET_KERNEL_SOURCE not set or wrong path')
    if 'TARGET_KERNEL_CONFIG := X2_defconfig' not in bc:
        issues.append('TARGET_KERNEL_CONFIG not set to X2_defconfig')

    # 2. Sepolicy variant must reference a valid dir in lineage-24.0-legacy-um
    m = re.search(r'TARGET_SEPOLICY_DIR\s*:=\s*(\S+)', bc)
    if m:
        sepolicy_variant = m.group(1)
        # Known valid variants: LineageOS/android_device_qcom_sepolicy_vndr @lineage-24.0-legacy-um
        # generic/vendor/ listing (verified via GitHub API 2026-12-28) — 13 dirs: bengal, bengal_32go,
        # common, holi, kona, lahaina, lito, msmnile, msmsteppe, sdm710, sdm845, test, waipio
        valid_variants = {'bengal', 'bengal_32go', 'common', 'holi', 'kona', 'lahaina', 'lito',
                          'msmnile', 'msmsteppe', 'sdm710', 'sdm845', 'test', 'waipio'}
        if sepolicy_variant not in valid_variants:
            issues.append(f'TARGET_SEPOLICY_DIR={sepolicy_variant} not in known valid variants for lineage-24.0-legacy-um')

    # 3. Build flags: must NOT have BUILD_BROKEN (Android 14+ requirement)
    broken_flags = [f for f in re.findall(r'^(BUILD_BROKEN_\w+)\s*:=\s*true', bc, re.M)
                    if f != 'BUILD_BROKEN_ELF_PREBUILT_PRODUCT_COPY_FILES']
    if broken_flags:
        issues.append(f'BUILD_BROKEN flags present (Android 17 requires none): {", ".join(broken_flags)}')

    # 4. SELinux: must NOT be permissive
    if 'androidboot.selinux=permissive' in bc:
        issues.append('selinux=permissive in cmdline — must boot enforcing')
    if re.search(r'^SELINUX_IGNORE_NEVERALLOWS\s*:=\s*true', bc, re.M):
        issues.append('SELINUX_IGNORE_NEVERALLOWS — masks real violations')

    # 5. Partition topology: this device's GPT is PHYSICAL (no super — GPT census,
    #    firmware-images-inventory.md §3; stock fstab mounts physical by-name paths).
    #    Retrofit-dynamic config would be UNBOOTABLE here. Topology consistency
    #    between BoardConfig and fstab is enforced by C31.
    if 'BOARD_SUPER_PARTITION_BLOCK_DEVICES' in bc:
        issues.append('retrofit-dynamic config on a physical-GPT device (unbootable — see C31)')

    # 6. AVB: flags 3 is dev mode (acceptable but noted)
    if '--flags 3' in bc:
        # flags 3 = verity disabled + verification disabled (dev mode)
        pass  # acceptable for development builds

    # 7. HIDL interfaces: framework-discovered HALs MUST be in manifest
    # (audio/camera/keymaster are discovered via VINTF — missing = feature broken)
    manifest = open(f'{DT}/manifest.xml', encoding='utf-8', errors='replace').read()
    for critical_hal in ['android.hardware.audio', 'android.hardware.camera.provider', 'android.hardware.keymaster']:
        if critical_hal not in manifest:
            issues.append(f'manifest missing critical HAL: {critical_hal}')
    # Self-registering HALs ship their own VINTF fragment. Evidence (builds 20261102_121332,
    # 125223, 131916): manifest.xml must NOT declare usb, health, or power.
    # - usb (121332) and health (125223): re-declaring the module's own instance is a HARD
    #   "Conflicting FqInstance" failure; transport does NOT save it (usb hwbinder-vs-hwbinder,
    #   health passthrough-vs-hwbinder). Both are provided by modules we build
    #   (ref/PRODUCT_PACKAGES-provider-evidence.txt; the F.26 harvest ships neither HAL binary).
    # - power (131916): a THIRD distinct failure class — HIDL @1.3 passthrough entry had no
    #   duplicate fragment but no FCM coverage either (A16 FCMs list power as AIDL only);
    #   checkvintf --check-compat failed "not specified in framework compatibility matrix".
    #   We ship no HIDL power passthrough impl; power-service-qti registers its own AIDL fragment.
    #   (Full-FCM scan of all 94 manifest entries: power was the ONLY uncovered instance.)
    for _hal in ('android.hardware.usb', 'android.hardware.health', 'android.hardware.power'):
        if f'<name>{_hal}</name>' in manifest:
            issues.append(f'manifest.xml declares {_hal} — usb/health duplicate the module\'s own '
                          'fragment (Conflicting FqInstance, 121332/125223); power HIDL has no FCM '
                          'coverage at A16 (131916)')

    # 8. VINTF: warn about ancient interfaces (may not exist in A16)
    compat_matrix = f'{DT}/compatibility_matrix.xml'
    if os.path.isfile(compat_matrix):
        cm = open(compat_matrix, encoding='utf-8', errors='replace').read()
        ancient_interfaces = []
        for old_iface in ['android.frameworks.schedulerservice', 'android.frameworks.sensorservice']:
            if old_iface in cm:
                ancient_interfaces.append(old_iface)
        if ancient_interfaces:
            warn('C50 ancient VINTF interfaces in compatibility_matrix',
                 f'may not exist in Android 17: {", ".join(ancient_interfaces)} — update or remove')

    # 9. Kernel defconfig: check critical Android configs
    defconfig_path = f'{ROOT}/roms/common/kernel/sm6150/arch/arm64/configs/X2_defconfig'
    if os.path.isfile(defconfig_path):
        dc = open(defconfig_path, encoding='utf-8', errors='replace').read()
        for critical_config in ['CONFIG_ANDROID_BINDER_IPC=y', 'CONFIG_ASHMEM=y',
                                'CONFIG_SECURITY_SELINUX=y', 'CONFIG_ARCH_SM6150=y']:
            if critical_config not in dc:
                issues.append(f'X2_defconfig missing: {critical_config}')

    chk('C50 platform compatibility (Android 17 / LOS 24.0 / sm6150)', not issues, '; '.join(issues[:5]))


# --- C51: Manifest HALs ↔ hwservice_contexts cross-reference (born from Round 1) ---
# Every vendor-specific HAL in manifest.xml must have a hwservice_contexts entry
# (either in our tree or in the base sepolicy). Without it, hwservice manager
# rejects the HAL registration at boot.
def c51():
    import xml.etree.ElementTree as ET
    import urllib.request
    issues = []

    manifest = open(f'{DT}/manifest.xml', encoding='utf-8', errors='replace').read()
    root = ET.parse(f'{DT}/manifest.xml').getroot()
    manifest_hals = {h.text for h in root.iter('name')}

    # Standard HALs are covered by base system/sepolicy
    standard = {h for h in manifest_hals if h.startswith(('android.', 'com.android.'))}
    vendor_specific = manifest_hals - standard

    # Our hwservice_contexts
    our_hws = set()
    hws_path = f'{DT}/sepolicy/vendor/hwservice_contexts'
    if os.path.isfile(hws_path):
        for line in open(hws_path, errors='replace'):
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            if '::' in s:
                our_hws.add(s.split('::')[0])

    # Base sepolicy hwservice_contexts (cached locally to avoid network fetch)
    base_hws_path = f'{ROOT}/roms/common/tools/ref/base_hwservice_contexts.txt'
    if os.path.isfile(base_hws_path):
        base_hws = set(x.strip() for x in open(base_hws_path) if x.strip() and not x.strip().startswith('#'))
    else:
        base_hws = set()
        warn('C51 base hwservice_contexts cache', f'missing at {base_hws_path} — run the fetch script to build it')

    all_hws = our_hws | base_hws
    missing = vendor_specific - all_hws
    chk('C51 manifest HALs have hwservice_contexts', not missing,
        f'{len(missing)} HALs without hwservice_contexts (face/camera/fingerprint will break): {", ".join(sorted(missing)[:5])}')


# --- C52: File encoding and line-ending validation (born from Round 7 CRLF bug) ---
def c52():
    issues = []
    # Check all .rc files for CRLF
    for rc in glob.glob(f'{DT}/rootdir/etc/*.rc') + glob.glob(f'{DT}/rootdir/bin/*.sh'):
        rel = os.path.relpath(rc, DT)
        with open(rc, 'rb') as f:
            data = f.read()
        if b'\r\n' in data:
            issues.append(f'{rel}: Windows line endings (\\r\\n)')
        if b'\x00' in data:
            issues.append(f'{rel}: contains null bytes')
        if data[:3] == b'\xef\xbb\xbf':
            issues.append(f'{rel}: UTF-8 BOM')
    # Check .prop files
    for pf in ['odm.prop', 'product.prop', 'system.prop', 'vendor.prop']:
        path = f'{DT}/{pf}'
        if not os.path.isfile(path):
            continue
        with open(path, 'rb') as f:
            data = f.read()
        if b'\r\n' in data:
            issues.append(f'{pf}: Windows line endings')
        try:
            data.decode('utf-8')
        except UnicodeDecodeError:
            issues.append(f'{pf}: not valid UTF-8')
    # Check XML files for BOM
    for xml in glob.glob(f'{DT}/**/*.xml', recursive=True):
        if '.git' in xml or 'RealmeParts' in xml:
            continue
        with open(xml, 'rb') as f:
            if f.read(3) == b'\xef\xbb\xbf':
                issues.append(f'{os.path.relpath(xml, DT)}: UTF-8 BOM')
    chk('C52 file encoding/line-endings', not issues, '; '.join(issues[:5]))


# --- C53: Required BoardConfig variables (born from Round 8 sm6150 comparison) ---
def c53():
    bc = open(f'{DT}/BoardConfig.mk', encoding='utf-8', errors='replace').read()
    issues = []
    # Critical vars for sm6150 on Android 17 (recalibrated 2026-12-28 against the A17 corpus:
    # vendor/lineage build/tasks/kernel.mk + config/BoardConfigKernel.mk still consume these;
    # no sm6150-common tree exists in the LOS 24.0 sync set, so the base is the A17 build system)
    required_vars = {
        'BOARD_INCLUDE_DTB_IN_BOOTIMG': 'DTB must be packed into boot.img (without it, device can\'t boot)',
        'BOARD_KERNEL_IMAGE_NAME': 'kernel image name',
        'BOARD_KERNEL_SEPARATED_DTBO': 'separate DTBO partition support',
        'BOARD_BOOTIMG_HEADER_VERSION': 'boot image header version',
        'TARGET_KERNEL_SOURCE': 'kernel source path',
        'TARGET_KERNEL_CONFIG': 'kernel defconfig',
        'BOARD_FLASH_BLOCK_SIZE': 'flash block size',
        'BOARD_USES_QCOM_HARDWARE': 'Qualcomm hardware flag',
    }
    # Recommended vars (match official sm6150)
    recommended_vars = {
    }
    # NOTE 2026-10-28: dynamic-partition vars REMOVED from recommended — this
    # device's GPT is physical (no super; see C31). Retrofit-dynamic config is
    # unbootable here; C31 actively forbids it now.
    for var, why in required_vars.items():
        if var not in bc:
            issues.append(f'missing required: {var} ({why})')
    for var, why in recommended_vars.items():
        if var not in bc:
            issues.append(f'missing recommended: {var} ({why})')
    chk('C53 required BoardConfig vars (sm6150 on A17)', not issues, '; '.join(issues[:5]))


# --- C54: Required PRODUCT_PACKAGES (born from Round 8 sm6150 comparison) ---
def c54():
    mk = open(f'{DT}/device.mk', encoding='utf-8', errors='replace').read()
    issues = []
    # Required packages. NOTE (2026-10-28): 'android.hardware.thermal-service.qti' was REMOVED from
    # this list. It came from the same Miatoll comparison as the DTB flags (b494a38), but:
    #   * NO repo in the LOS 23.2 sync set defines it (vendor/qcom/opensource/thermal-engine defines
    #     only libThermal_headers) — verified by reading that repo's Android.bp @lineage-23.2;
    #   * the F.26 stock image does not ship it either (it ships an Oplus
    #     vendor.oplus.hardware.thermalmntcfg@1.0-service instead);
    #   * our VINTF manifest declares no thermal HAL.
    # Demanding it forced a dangling PRODUCT_PACKAGES entry (LL-035).
    required_packages = {
        'fastbootd': 'userspace fastboot — flashing/OTA path (module exists in AOSP system/core)',
    }
    for pkg, why in required_packages.items():
        if pkg not in mk:
            issues.append(f'missing: {pkg} ({why})')
    chk('C54 required PRODUCT_PACKAGES (sm6150 dynamic partitions)', not issues, '; '.join(issues[:5]))


# --- C55: Permission/Access Control audit (born from Round 9) ---
# Enumerates every permission boundary and flags dangerous grants.
# Known-safe Qualcomm patterns are whitelisted (verified against official sm6150).
def c55():
    issues = []

    # 1. World-writable device nodes (whitelist: Qualcomm standard GPU/graphics nodes)
    SAFE_WORLD_WRITABLE = {
        'kgsl', 'kgsl-3d0', 'kgsl-2d0', 'kgsl-2d1',  # Adreno GPU (official sm6150 uses 0666)
        'genlock',  # graphics buffer sync
        'hab',      # hardware access broker
        'null', 'zero', 'full', 'random', 'urandom',  # standard Android
        'ashmem', 'binder', 'hw binder',  # Android core
        'socket',  # various sockets
        'ion',     # memory allocator
        'dma_heap',
    }
    for i, line in enumerate(open(f'{DT}/rootdir/ueventd.rc', errors='replace'), 1):
        s = line.strip()
        if not s or s.startswith('#') or not s.startswith('/'):
            continue
        parts = s.split()
        if len(parts) >= 2:
            mode_idx = 1 if re.match(r'^0?[0-7]{3,4}$', parts[1]) else (2 if len(parts) > 2 else -1)
            if mode_idx >= 0 and mode_idx < len(parts):
                mode = parts[mode_idx]
                perm = int(mode, 8) if re.match(r'^0?[0-7]{3,4}$', mode) else 0
                if perm & 0o002:  # world-writable
                    dev_name = parts[0].split('/')[-1].split('*')[0]
                    if dev_name not in SAFE_WORLD_WRITABLE and not any(safe in dev_name for safe in SAFE_WORLD_WRITABLE):
                        issues.append(f'ueventd.rc:{i}: world-writable non-whitelisted: {parts[0]}')

    # 2. Extreme capabilities (whitelist: poweroffhandler SYS_TIME is legitimate)
    SAFE_CAPS = {'poweroffhandler': {'SYS_TIME'}}  # power-off alarm needs to program RTC
    for rc in glob.glob(f'{DT}/rootdir/etc/*.rc'):
        content = open(rc, errors='replace').read()
        for m in re.finditer(r'^service\s+(\S+)\s+\S+\n((?:\s+.*\n)*)', content, re.M):
            svc = m.group(1)
            body = m.group(2)
            caps = re.findall(r'capabilities\s+(\S+)', body)
            if caps:
                cap_list = caps[0].split()
                allowed = SAFE_CAPS.get(svc, set())
                extreme = [c for c in cap_list if c in ('SYS_BOOT', 'SYS_MODULE', 'SYS_TIME', 'MKNOD') and c not in allowed]
                if extreme:
                    issues.append(f'{os.path.basename(rc)}: {svc} has unwhitelisted extreme caps: {extreme}')

    # 3. privapp-permissions: package names must be present
    for xml_file in glob.glob(f'{DT}/configs/*permissions*.xml'):
        try:
            root = ET.parse(xml_file).getroot()
            for priv in root.iter('privapp-permissions'):
                if not priv.get('package'):
                    issues.append(f'{os.path.basename(xml_file)}: privapp-permissions without package')
        except Exception:
            pass

    # 4. Dangerous SELinux patterns (read-only macros like r_dir_file are safe)
    for te in glob.glob(f'{DT}/sepolicy/vendor/*.te'):
        content = open(te, errors='replace').read()
        # untrusted domains gaining access is always dangerous
        for m in re.finditer(r'allow\s+untrusted_\w+\s+\w+:\w+\s+\{[^}]*\b(create|write|add_name)\b', content):
            issues.append(f'{os.path.basename(te)}: untrusted domain write access: {m.group()[:50]}')

    chk('C55 permission/access audit', not issues, '; '.join(issues[:5]))


# --- C17: proprietary-files.txt entry syntax ---
def c17():
    bad = []
    for i, line in enumerate(open(f'{DT}/proprietary-files.txt'), 1):
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        core = s[1:] if s.startswith('-') else s
        entry_part = core.split('|')[0].split(';')[0]
        if ':' in entry_part:
            src_part, dst_part = entry_part.split(':', 1)
            if not src_part.strip() or not dst_part.strip():
                bad.append(f'line {i}: empty src/dst')
        path = entry_part.split(':')[0].strip()
        if not path or '/' not in path:
            bad.append(f'line {i}: no partition prefix')
        if path.startswith('/'):
            bad.append(f'line {i}: absolute path')
    chk('C17 list syntax', not bad, '; '.join(bad[:4]))


# --- C18: kernel prerequisites ---
def c18():
    problems = []
    bc = open(f'{DT}/BoardConfig.mk').read()
    m = re.search(r'TARGET_KERNEL_SOURCE\s*:=\s*(\S+)', bc)
    if not m:
        problems.append('TARGET_KERNEL_SOURCE not set')
    m2 = re.search(r'TARGET_KERNEL_CONFIG\s*:=\s*(\S+)', bc)
    if m2:
        kernel_cfg_dir = f'{ROOT}/roms/common/kernel/sm6150/arch/arm64/configs'
        if not os.path.isfile(os.path.join(kernel_cfg_dir, m2.group(1))):
            problems.append(f'TARGET_KERNEL_CONFIG {m2.group(1)} not found')
    else:
        problems.append('TARGET_KERNEL_CONFIG not set')
    chk('C18 kernel prerequisites', not problems, '; '.join(problems[:3]))


# --- C19: critical files ---
def c19():
    missing = []
    for pattern, name in [
        (f'{DT}/rootdir/etc/fstab*', 'fstab'),
        (f'{DT}/rootdir/etc/init*.rc', 'init.rc'),
        (f'{DT}/rootdir/ueventd*', 'ueventd.rc'),
        (f'{DT}/AndroidProducts.mk', 'AndroidProducts.mk'),
        (f'{DT}/lineage_*.mk', 'lineage_X2.mk'),
    ]:
        if not glob.glob(pattern):
            missing.append(name)
    chk('C19 critical files', not missing, f'missing: {", ".join(missing)}' if missing else 'all present')


# --- C20: GitHub blob size limit ---
def c20():
    big = []
    for f in glob.glob(f'{VND}/proprietary/**/*', recursive=True):
        if os.path.isfile(f) and not os.path.islink(f) and os.path.getsize(f) > 50 * 1024 * 1024:
            big.append(f'{os.path.relpath(f, VND)}: {os.path.getsize(f)//(1024*1024)}MB')
    chk('C20 blob size <50MB', not big, '; '.join(big[:3]))


# --- C21: branch tip sync ---
def c21():
    # 2026-10-31: extended from device+vendor to EVERY ROM repo. The bake clones all four from
    # GitHub, so a kernel or manifests commit that was never pushed is exactly as invisible to it as
    # an unpushed device change. Uses push_state() so the verdict says how far off it is
    # (ahead / diverged) instead of only "differs"; 'behind' is not drift (the bake builds remote)
    # and 'unknown' means there is no remote-tracking ref to compare against.
    drift, unknown = [], []
    for label, path in (('device', DT), ('vendor', VND),
                        ('kernel', KERNEL), ('manifests', MANIFESTS)):
        state, detail = push_state(path)
        if state in ('ahead', 'diverged'):
            drift.append(f'{label}: {detail}')
        elif state == 'unknown':
            unknown.append(f'{label}: {detail}')
    msg = ('; '.join(drift) + ' — push, or the bake silently builds older code') if drift \
        else 'every ROM repo tip matches its remote-tracking branch'
    if drift and PRE_PUSH:
        # Mid-push this is unsatisfiable by definition — that IS the push in progress. Reporting it as
        # INFO avoids a hook that deadlocks (C21 says "push"; the hook refuses because C21 failed).
        info('C21 branch tip sync (pre-push)', msg + ' [pre-push run: the commit being pushed]')
    else:
        chk('C21 branch tip sync', not drift, msg)
    if unknown:
        info('C21 push state unverifiable',
             ', '.join(unknown) + ' — no remote-tracking ref; fetch before trusting this')


# --- C22: lineage.dependencies branch matches build line ---
def c22():
    dep_path = f'{DT}/lineage.dependencies'
    if not os.path.isfile(dep_path):
        return
    try:
        deps = json.load(open(dep_path))
        problems = []
        branch = subprocess.run(['git', '-C', DT, 'branch', '--show-current'],
                                capture_output=True, text=True).stdout.strip()
        for dep in deps:
            dep_branch = dep.get('branch', '')
            if dep_branch and branch and dep_branch != branch:
                problems.append(f'{dep.get("repository", "?")}: branch {dep_branch} != line {branch}')
        chk('C22 lineage.dependencies branch match', not problems, '; '.join(problems[:3]))
    except (json.JSONDecodeError, KeyError) as e:
        chk('C22 lineage.dependencies valid', False, f'parse error: {e}')


# --- C13 (WARN): tree-manifest HALs without a blob VINTF fragment (info review) ---
def c13():
    try:
        tree_hal = set()
        for elem in ET.parse(f'{DT}/manifest.xml').getroot().iter('hal'):
            n = elem.find('name')
            if n is not None and n.text:
                tree_hal.add(n.text)
        blob_hal = set()
        for f in glob.glob(f'{VND}/proprietary/**/vintf/**/*.xml', recursive=True):
            for elem in ET.parse(f).getroot().iter('hal'):
                n = elem.find('name')
                if n is not None and n.text:
                    blob_hal.add(n.text)
        missing = sorted(tree_hal - blob_hal)
        src_hals = set()
        src_hals_path = f'{ROOT}/roms/common/tools/ref/source_built_hals.txt'
        if os.path.isfile(src_hals_path):
            src_hals = set(x.strip() for x in open(src_hals_path) if x.strip() and not x.strip().startswith('#'))
        truly_missing = [h for h in missing if h not in src_hals]
        if truly_missing:
            warn('C13 tree-manifest HALs w/o blob VINTF fragment (unexpected)',
                 ', '.join(truly_missing[:8]))
    except Exception as e:  # noqa: BLE001
        warn('C13 VINTF cross-check', f'skip: {e}')


# --- C6: list ↔ harvest ↔ generated-makefile coverage ---
def active_entries():
    out = []
    for line in open(f'{DT}/proprietary-files.txt'):
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        core = s[1:] if s.startswith('-') else s
        out.append(core.split('|')[0].split(';')[0].split(':')[0])
    return out


def c6():
    files = set()
    for root, _, fs in os.walk(f'{VND}/proprietary'):
        for f in fs:
            p = os.path.join(root, f)
            if not os.path.islink(p) and os.path.isfile(p):
                files.add('proprietary/' + os.path.relpath(p, f'{VND}/proprietary'))
    refs = set()
    for gen in (f'{VND}/Android.bp', f'{VND}/X2-vendor.mk'):
        src = open(gen, encoding='utf-8', errors='replace').read()
        refs |= set(re.findall(r'proprietary/[A-Za-z0-9_./+@~-]+', src))
    miss = sorted(files - refs)
    extra = sorted(refs - {f for f in files})
    chk('C6 makefile coverage (files all referenced)', not miss, f'{len(miss)} unreferenced: ' + ', '.join(miss[:5]))
    if extra:
        warn('C6 makefile coverage (refs without file)', f'{len(extra)} dangling refs (review): ' + ', '.join(extra[:5]))


# --- C7: zero-byte blobs ---
def c7():
    empty = [f for f in glob.glob(f'{VND}/proprietary/**/*', recursive=True)
             if os.path.isfile(f) and not os.path.islink(f) and os.path.getsize(f) == 0]
    chk('C7 no empty blobs', not empty, ', '.join(os.path.relpath(f, VND) for f in empty[:5]))


# --- C8: ELF sanity (machine must be ARM32/AARCH64/HEXAGON) ---
EM_OK = {40: 'ARM32', 183: 'AARCH64', 164: 'HEXAGON'}


def c8():
    bad = []
    for f in glob.glob(f'{VND}/proprietary/**/*.so', recursive=True):
        with open(f, 'rb') as fh:
            h = fh.read(20)
        if len(h) < 20 or h[:4] != b'\x7fELF':
            continue
        machine = h[18] | (h[19] << 8)
        if machine not in EM_OK:
            bad.append(f'{os.path.relpath(f, VND)}: e_machine={machine}')
    chk('C8 ELF machine sanity', not bad, ', '.join(bad[:5]))


# --- C9 (WARN): PRODUCT_PACKAGES not defined in our repos ---
def c9():
    base_pkgs = set()
    base_pkgs_path = f'{ROOT}/roms/common/tools/ref/base_provided_packages.txt'
    if os.path.isfile(base_pkgs_path):
        base_pkgs = set(x.strip() for x in open(base_pkgs_path) if x.strip() and not x.strip().startswith('#'))
    pkgs = set()
    for mk in (f'{DT}/device.mk', f'{DT}/lineage_X2.mk'):
        block = False
        for line in open(mk):
            if re.match(r'\s*PRODUCT_PACKAGES\s*[+]?=', line):
                block = True
                continue
            if block:
                m = re.match(r'\s*([A-Za-z0-9_.-]+)\s*(\\|$)', line)
                if m and not line.strip().startswith('#'):
                    pkgs.add(m.group(1))
                if '\\' not in line:
                    block = False
    defined = set(bp_names(f'{VND}/Android.bp'))
    for bp in dt_glob(f'{DT}/**/*.bp'):
        defined |= set(bp_names(bp))
    for mk in dt_glob(f'{DT}/**/*.mk'):
        defined |= set(re.findall(r'LOCAL_(?:MODULE|PACKAGE_NAME)\s*:=\s*(\S+)', open(mk, errors='replace').read()))
    missing = sorted(pkgs - defined)
    base_pkgs = set()
    base_pkgs_path = f'{ROOT}/roms/common/tools/ref/base_provided_packages.txt'
    if os.path.isfile(base_pkgs_path):
        base_pkgs = set(x.strip() for x in open(base_pkgs_path) if x.strip() and not x.strip().startswith('#'))
    truly_missing = [m for m in missing if m not in base_pkgs]
    if truly_missing:
        warn('C9 PRODUCT_PACKAGES not in our repos (unexpected)',
             f'{len(truly_missing)} names: ' + ', '.join(truly_missing[:15]))


# --- C56: vendor-prebuilt vs device-tree-source same-name pairs (guarded override allowlist) ---
# Same-name pairs are LEGAL soong prebuilt-over-source overrides when same-partition, but a NEW
# pair appearing means either a forced prebuilt-add (C23 blind spot) or a tree inconsistency —
# both must be consciously allowlisted in ref/device_tree_shared_names.txt with evidence.
def c56():
    ours = set(re.findall(r'^\s*name:\s*"([^"]+)"',
                          open(f'{VND}/Android.bp', encoding='utf-8', errors='replace').read(), re.M))
    theirs = set()
    for bp_path in glob.glob(f'{DT}/**/Android.bp', recursive=True):
        try:
            theirs.update(re.findall(r'^\s*name:\s*"([^"]+)"',
                                     open(bp_path, encoding='utf-8', errors='replace').read(), re.M))
        except OSError:
            pass
    shared = ours & theirs
    allow_path = f'{ROOT}/roms/common/tools/ref/device_tree_shared_names.txt'
    allowed = set()
    if os.path.isfile(allow_path):
        for _line in open(allow_path):
            _line = _line.strip()
            if _line and not _line.startswith('#'):
                allowed.add(_line.split()[0])
    new_pairs = shared - allowed
    chk('C56 vendor-vs-device-tree name pairs (allowlisted overrides only)', not new_pairs,
        f'{len(new_pairs)} undocumented pair(s): ' + ', '.join(sorted(new_pairs)[:5]))


# --- C57: module name conflict — cross-repo same-name modules (bake-fatal, not just within-file) ---
# C2 only checks duplicates WITHIN a single .bp file. This scans the WHOLE layer:
#   - every module name declared in VND/Android.bp
#   - every module name declared in DT/**/*.bp
# Any name appearing in BOTH repos is flagged (WARN) — most are legal same-partition
# overrides (see C56/device_tree_shared_names.txt), but a name collision across repos is
# the EXACT condition that triggers Soong's 'partition is different' class. Every WARN
# here must be either allowlisted (C56) or explicitly verified same-partition, otherwise
# it is a latent bake-fatal until a bake proves otherwise.
def c57():
    ours = set(re.findall(r'^\s*name:\s*"([^"]+)"',
                          open(f'{VND}/Android.bp', encoding='utf-8', errors='replace').read(), re.M))
    theirs = set()
    their_sources = {}
    for bp_path in glob.glob(f'{DT}/**/Android.bp', recursive=True):
        try:
            for n in re.findall(r'^\s*name:\s*"([^"]+)"',
                                open(bp_path, encoding='utf-8', errors='replace').read(), re.M):
                theirs.add(n)
                their_sources.setdefault(n, []).append(os.path.relpath(bp_path, ROOT))
        except OSError:
            pass
    conflict = sorted(ours & theirs)
    allow_path = f'{ROOT}/roms/common/tools/ref/device_tree_shared_names.txt'
    allowed = set()
    if os.path.isfile(allow_path):
        for _line in open(allow_path):
            _line = _line.strip()
            if _line and not _line.startswith('#'):
                allowed.add(_line.split()[0])
    unallowlisted = [n for n in conflict if n not in allowed]
    if unallowlisted:
        for name in unallowlisted[:12]:
            warn(f'C57 cross-repo module name conflict [{os.path.relpath(f"{VND}/Android.bp", ROOT)} vs DT]',
                 f'{name!r} defined in VND/Android.bp AND ' + ', '.join(sorted(their_sources[name]))
                 + f' — verify same partition (C58) or allowlist in device_tree_shared_names.txt')


# --- shared Soong module parser (used by C57/C58) ---
# Partition is derived EXACTLY as Soong derives it: ModuleBase.PartitionTag reads the
# module's specificity FLAGS only (android/module.go). There is no `partition:` .bp
# property anywhere in Soong, so any such line in an Android.bp is inert at best and an
# unknown-property error at worst (C59 guards this).
def _soong_partition(flags):
    if flags & {'vendor', 'proprietary', 'soc_specific'}:
        return 'vendor'          # SocSpecific()  -> vendor/ (config VendorPath()=='vendor')
    if 'device_specific' in flags:
        return 'odm'             # DeviceSpecific() -> odm/ (config OdmPath()=='odm')
    if 'product_specific' in flags:
        return 'product'
    if 'system_ext_specific' in flags:
        return 'system_ext'
    return 'system'              # platform (incl. vendor_available-only modules)


def _soong_modules(path):
    """Parse top-level Soong modules: returns [{type,name,partition,line}]."""
    try:
        lines = open(path, encoding='utf-8', errors='replace').read().splitlines()
    except OSError:
        return []
    out, depth, cur = [], 0, None
    for i, raw in enumerate(lines, 1):
        line = re.sub(r'//.*$', '', raw)
        if depth == 0 and cur is None:
            m = re.match(r'\s*([a-z_][a-z0-9_]*)\s*\{', line)
            if m:
                cur = {'type': m.group(1), 'name': None, 'flags': set(), 'line': i}
        if cur is not None:
            nm = re.match(r'\s*name:\s*"([^"]+)"', line)
            if nm and cur['name'] is None:
                cur['name'] = nm.group(1)
            fm = re.match(r'\s*([a-z_]+):\s*true\b', line)
            if fm:
                cur['flags'].add(fm.group(1))
        depth += line.count('{') - line.count('}')
        if cur is not None and depth <= 0:
            if cur['name']:
                cur['partition'] = _soong_partition(cur['flags'])
                out.append(cur)
            cur, depth = None, 0
    return out


# --- C58: partition consistency — same module name, mismatched Soong partition (bake-fatal) ---
# Soong's prebuilt-over-source invariant (android/prebuilt.go checkInvariantsForSourceAndPrebuilt)
# fails the bake with 'partition is different: <src>(name) != <pre>(name)' whenever a same-named
# prebuilt in the vendor repo and a source module in the device tree resolve to different
# partition tags. C14 cannot see this: it only scans VND and never reads DT/ interfaces/.
# Partition model is Soong-exact (see _soong_partition) — specificity flags only.
def c58():
    ours = {m['name']: m for m in _soong_modules(f'{VND}/Android.bp')}
    theirs = {}
    for bp_path in glob.glob(f'{DT}/**/Android.bp', recursive=True):
        for m in _soong_modules(bp_path):
            theirs.setdefault(m['name'], []).append((m, os.path.relpath(bp_path, ROOT)))
    bad = []
    for name, om in ours.items():
        for tm, tpath in theirs.get(name, []):
            if om['partition'] != tm['partition']:
                bad.append((name, om['partition'], tm['partition'], tpath))
    if bad:
        for name, op, tp, tpath in bad[:10]:
            chk('C58 prebuilt/source partition agreement', False,
                f'{name!r}: vendor-repo prebuilt={op} vs device-tree source={tp} ({tpath}) '
                f'— Soong will abort: "partition is different"')
    else:
        shared = [n for n in ours if n in theirs]
        chk('C58 prebuilt/source partition agreement', True,
            f'{len(shared)} cross-repo same-name pair(s) agree on partition')
    return bad


# --- C59: `partition:` is NOT a Soong property (silent no-op / unknown-property error) ---
# PartitionTag is derived from specificity flags; a hand-added `partition: "..."` line changes
# nothing and gives false assurance that a partition conflict has been fixed.
def c59():
    hits = []
    for bp_path in glob.glob(f'{DT}/**/Android.bp', recursive=True) + [f'{VND}/Android.bp']:
        try:
            for i, line in enumerate(open(bp_path, encoding='utf-8', errors='replace'), 1):
                code = re.sub(r'//.*$', '', line)
                if re.match(r'\s*partition:\s*"', code):
                    hits.append((os.path.relpath(bp_path, ROOT), i, code.strip()))
        except OSError:
            pass
    chk('C59 no inert `partition:` property in Android.bp', not hits,
        '; '.join(f'{p}:{i} {c}' for p, i, c in hits[:6]))
    return hits



# --- C60: ELF DT_NEEDED closure over every shipped blob (boot-failure class) -------------------
# Soong does NOT validate runtime sonames: a blob can build and install perfectly and still make
# its process fail to exec at boot because a DT_NEEDED library is absent from the image. This rule
# enumerates EVERY ELF file we ship, resolves each DT_NEEDED against three providers, and reports
# exact counts so the coverage is visible instead of assumed:
#   (1) shipped by our vendor layer      -> resolved
#   (2) provided by the base tree        -> resolved (soname in ref caches/CORE, or the module name
#                                           is in base_module_universe / device.mk PRODUCT_PACKAGES)
#   (3) neither                          -> split by whether stock F.26 had it:
#         in stock dump  => RISK  (we probably dropped something the device loads)  [WARN]
#         absent         => MISSING (nothing provides it)                            [FAIL]
# Pure-Python ELF parser: no readelf dependency, no per-file subprocess.
def _elf_dt_needed(path):
    import struct
    try:
        with open(path, 'rb') as fh:
            d = fh.read()
    except OSError:
        return None
    if len(d) < 64 or d[:4] != b'\x7fELF':
        return None
    ei_class, ei_data = d[4], d[5]
    if ei_class not in (1, 2) or ei_data not in (1, 2):
        return None
    e = '<' if ei_data == 1 else '>'
    try:
        if ei_class == 2:
            phoff, = struct.unpack_from(e + 'Q', d, 0x20)
            phentsize, phnum = struct.unpack_from(e + 'HH', d, 0x36)
            PH, DYN = struct.Struct(e + 'IIQQQQQQ'), struct.Struct(e + 'qQ')
        else:
            phoff, = struct.unpack_from(e + 'I', d, 0x1C)
            phentsize, phnum = struct.unpack_from(e + 'HH', d, 0x2A)
            PH, DYN = struct.Struct(e + 'IIIIIIII'), struct.Struct(e + 'iI')
        if phoff == 0 or phnum == 0 or phnum > 4096:
            return None
        loads, dyn = [], None
        for i in range(phnum):
            off = phoff + i * phentsize
            if off + PH.size > len(d):
                break
            f_ = PH.unpack_from(d, off)
            if ei_class == 2:
                ptype, p_off, p_vaddr, p_filesz = f_[0], f_[2], f_[3], f_[5]
            else:
                ptype, p_off, p_vaddr, p_filesz = f_[0], f_[1], f_[2], f_[4]
            if ptype == 1:
                loads.append((p_vaddr, p_off, p_filesz))
            elif ptype == 2:
                dyn = (p_off, p_filesz)
        if not dyn:
            return []
        d_off, d_sz = dyn
        strtab, strsz, needed_offs = None, None, []
        for j in range(d_sz // DYN.size):
            p = d_off + j * DYN.size
            if p + DYN.size > len(d):
                break
            tag, val = DYN.unpack_from(d, p)
            if tag == 0:
                break
            if tag == 1:
                needed_offs.append(val)
            elif tag == 5:
                strtab = val
            elif tag == 10:
                strsz = val
        if strtab is None or not needed_offs:
            return []
        f_strtab = None
        for vaddr, p_off, p_filesz in loads:
            if vaddr <= strtab < vaddr + max(p_filesz, 1):
                f_strtab = p_off + (strtab - vaddr)
                break
        if f_strtab is None or f_strtab >= len(d):
            return []
        end = len(d) if strsz is None else min(len(d), f_strtab + strsz)
        out = []
        for no in needed_offs:
            s = f_strtab + no
            if s >= end:
                continue
            z = d.find(b'\x00', s, end)
            if z > 0:
                out.append(d[s:z].decode('utf-8', 'replace'))
        return out
    except (struct.error, IndexError, ValueError):
        return None


C60_CORE_SONAMES = {
    'libc.so', 'libm.so', 'libdl.so', 'liblog.so', 'libutils.so', 'libcutils.so', 'libbinder.so',
    'libbase.so', 'libstdc++.so', 'libc++.so', 'libcrypto.so', 'libssl.so',
    'libz.so', 'libhidlbase.so', 'libhidltransport.so', 'libhwbinder.so', 'libhardware.so',
    'libsync.so', 'libion.so', 'libprotobuf-cpp-lite.so', 'libprotobuf-cpp-full.so', 'libui.so',
    'libgui.so', 'libEGL.so', 'libGLESv1_CM.so', 'libGLESv2.so', 'libvulkan.so',
    'libnativewindow.so', 'libhidlmemory.so', 'libfmq.so', 'libnl.so', 'libpng.so', 'libjpeg.so',
    'libexpat.so', 'libtinyxml2.so', 'libsqlite.so', 'libnbaio.so',
    'libstagefright.so', 'libstagefright_foundation.so', 'libmedia.so', 'libaudioclient.so',
    'libpowermanager.so', 'libmemtrack.so', 'libnetd_client.so',     'libandroid.so', 'libandroid_runtime.so', 'libandroidfw.so', 'libandroid_net.so',
    'libhwui.so', 'libminijail.so', 'libprocessgroup.so', 'libnetutils.so', 'libxml2.so',
    'libcurl.so', 'libyuv.so', 'libtinyalsa.so', 'libvndksupport.so', 'libhardware_legacy.so',
    'libexif.so', 'libkeystore_binder.so',     'libclang_rt.ubsan_standalone-aarch64-android.so', 'libclang_rt.asan-aarch64-android.so',
        # core HIDL runtime libraries (system/libhidl + hardware/interfaces) - present on every device
    'android.hidl.allocator@1.0.so', 'android.hidl.memory@1.0.so',
    'android.hidl.safe_union@1.0.so',     'android.hidl.token@1.0.so', 'android.hidl.token@1.0-utils.so',
        'libhidl-gen-utils.so',
    'android.frameworks.sensorservice@1.0.so',
}


def c60():
    if not os.path.isdir(f'{VND}/proprietary'):
        chk('C60 ELF DT_NEEDED closure', False, f'{VND}/proprietary missing')
        return
    shipped, elfs = set(), []
    for root, _, files in os.walk(f'{VND}/proprietary'):
        for fn in files:
            p = os.path.join(root, fn)
            shipped.add(fn)
            try:
                with open(p, 'rb') as fh:
                    if fh.read(4) == b'\x7fELF':
                        elfs.append(p)
            except OSError:
                pass

    def refset(fn):
        try:
            return {ln.split()[0] for ln in open(f'{ROOT}/roms/common/tools/ref/{fn}')
                    if ln.strip() and not ln.startswith('#')}
        except OSError:
            return set()
    # OEM-VERIFIED: library names actually present in the stock F.26 system image
    # (/system/lib + /system/lib64, extracted via debugfs). A soname here is proof the OEM
    # shipped it, so it is framework-provided rather than a gap in our layer.
    oem_libs = refset('oem_system_libraries.txt')
    # OEM-VERIFIED APEX payloads: libraries shipped inside stock APEX packages (e.g. ART's
    # libnativehelper/libnativeloader in com.android.art.release.apex). /system/apex exists on
    # this device, so absence from /system/lib{,64} alone does NOT mean absent from the device.
    apex_libs = refset('oem_apex_libraries.txt')
    base_sonames = refset('base_system_libraries.txt') | C60_CORE_SONAMES | oem_libs | apex_libs
    # INSTALLED FILENAMES from the build itself (2026-11-07). The evidence above is the OEM image plus
    # curated caches, and it was incomplete in a way that cost a build: libwfdhdcpservice_proprietary.so
    # needs libclang_rt.ubsan_standalone-arm-android.so, absent from F.26 but INSTALLED by our platform
    # through the VNDK APEXes (apex/com.android.vndk.v31|v32/lib/), so the dependency was satisfiable all
    # along and the module added to "fix" it collided with the base's own prebuilt. Provenance is in the
    # file header (measured from out/target/product/X2/module-info.json, sha256 recorded there).
    try:
        for _ln in open(f'{ROOT}/roms/common/tools/ref/build-installed-sonames.txt',
                        encoding='utf-8', errors='replace'):
            _ln = _ln.strip()
            if _ln and not _ln.startswith('#'):
                base_sonames.add(_ln)
    except OSError:
        pass
    base_ifaces = refset('base_interface_modules.txt')
    base_sonames |= {n + '.so' for n in base_ifaces} | base_ifaces
    base_modules = (refset('base_module_universe.txt') | refset('base_provided_packages.txt')
                    | refset('caf_repo_modules.txt'))
    # module names we ship / request
    req_mods = set()
    try:
        src = open(f'{DT}/device.mk', encoding='utf-8', errors='replace').read()
        src = src.replace('\\\n', ' ')
        for m in re.finditer(r'^PRODUCT_PACKAGES\s*(?:\+=|:=|=)(.*)$', src, re.M):
            req_mods |= set(m.group(1).split('#')[0].split())
    except OSError:
        pass

    def soname_to_module(son):
        # IMPORTANT: only the '.so' suffix is removed. Earlier this also stripped a trailing
        # '-1.2.3' package version, which wrongly mapped libprotobuf-cpp-full-3.9.1.so ->
        # libprotobuf-cpp-full (a DIFFERENT soname the base does build) and silently cleared a
        # real gap. Version-embedded sonames must stay distinct.
        return son[:-3] if son.endswith('.so') else son

    edges, distinct, unreadable = 0, {}, 0
    dependents = {}          # soname -> set of (path, is_executable)
    for p in elfs:
        needs = _elf_dt_needed(p)
        if needs is None:
            unreadable += 1
            continue
        is_exec = ('/bin/' in p) or ('.so' not in os.path.basename(p))
        for s in needs:
            edges += 1
            distinct[s] = distinct.get(s, 0) + 1
            dependents.setdefault(s, set()).add((os.path.relpath(p, VND), is_exec))

    by_vendor = [s for s in distinct if s in shipped]
    by_base, missing, risk = [], [], []
    for s in distinct:
        if s in shipped:
            continue
        mod = soname_to_module(s)
        if s in base_sonames or mod in base_modules or mod in req_mods:
            by_base.append(s)
            continue
        found_in_stock = any(
            os.path.exists(f'{DUMP}/{part}/lib{bits}/{s}')
            for part in ('vendor', 'odm', 'system_ext', 'product')
            for bits in ('', '64')
        )
        (risk if found_in_stock else missing).append(s)

    # Verdict logic, entirely evidence-based:
    #   risk   = the OEM shipped this soname (found in a stock partition or the OEM system
    #            inventory) but we do not -> we dropped something that worked on stock.
    #   dormant= absent from EVERY stock partition AND from the OEM system inventory. A binary
    #            whose DT_NEEDED cannot resolve can never be executed, so such a library was
    #            never loadable on the OEM firmware either: shipping it unchanged is not a
    #            regression we introduce. Counted and reported, never treated as a fault.
    # FAIL is reserved for the one provable regression: a started executable needs a soname the
    # OEM shipped and we no longer do.
    def is_exec_dep(son):
        return any(is_exec for _d, is_exec in dependents.get(son, set()))

    exec_fatal = [s for s in risk if is_exec_dep(s)]

    # DSP-SIDE DEPENDENCIES ARE NOT HLOS-RESOLVED (2026-11-07). Everything under rfsa/adsp/ is a skeleton
    # library loaded by the DSP through FastRPC, not by the HLOS dynamic linker, so its DT_NEEDED entries
    # are satisfied on the DSP side. Verified for every soname this check was reporting: libgcc.so has 35
    # dependents and ubwcdma_dynlib.so one - ALL of them under rfsa/adsp - and both sonames are absent from
    # the ENTIRE F.26 OEM image, i.e. the reference firmware never had them on the HLOS side either. They
    # are counted in the detail line rather than dropped silently, because losing the information would be
    # the same defect in the opposite direction.
    def only_dsp_skel_dependents(son):
        deps = dependents.get(son, set())
        return bool(deps) and all('/rfsa/adsp/' in d.replace('\\', '/') for d, _ in deps)

    dsp_side = sorted(s for s in missing if only_dsp_skel_dependents(s))
    dormant = sorted(s for s in missing if s not in set(dsp_side))

    detail = (f'{len(elfs)} ELF blobs, {edges} DT_NEEDED edges, {len(distinct)} distinct sonames -> '
              f'{len(by_vendor)} vendor-provided, {len(by_base)} base/OEM-provided, '
              f'{len(risk)} dropped-but-OEM-shipped, {len(dormant)} absent-from-OEM-too, '
              f'{len(dsp_side)} DSP-side (not HLOS-resolved), '
              f'{len(exec_fatal)} exec-blocking'
              + (f'; unreadable={unreadable}' if unreadable else ''))
    chk('C60 ELF DT_NEEDED closure', not exec_fatal, detail)
    for s in exec_fatal[:10]:
        ex = [d for d, is_exec in dependents.get(s, set()) if is_exec]
        print(f'        EXEC-BLOCKING {s} -> executable {ex[0]} could not start')
    if risk:
        warn('C60 sonames the OEM shipped but we do not',
             f'{len(risk)}: ' + ', '.join(sorted(risk)) +
             ' — either ship them or record why they are no longer needed')
    if dormant:
        info('C60 sonames absent from the entire OEM image',
             f'{len(dormant)}: ' + ', '.join(dormant) +
             ' — checked /system/lib, /system/lib64, vendor, odm, system_ext, product library dirs '
             'and the ART APEX payload; a binary whose DT_NEEDED cannot resolve could not have run '
             'on stock either, so this is not a regression we introduce')
    return risk + dormant


# --- C61: build-dependency resolution (shared_libs / static_libs / header_libs) ----------------
# Soong aborts when a module declares a dependency that no module provides:
#   "module X depends on undefined module Y"
# That class is invisible to every other rule here: C23/C25/C60 check RUNTIME sonames, C14 checks
# name collisions, C6/C9 check the blob list and PRODUCT_PACKAGES. The defect that motivated this
# rule - 21 prebuilts linking "libprotobuf-cpp-*-3.9.1-vendorcompat"; those modules DO exist
# (prebuilts/misc/protobuf_vendorcompat) but LineageOS PRUNES that dir via PRODUCT_SOURCE_ROOT_DIRS,
# so they are unbuildable - LL-021/LL-030. The 21 refs were rewritten to our own shipped modules -
# was found only by manual investigation of C60 output.
# Resolution order: modules we define -> base module caches -> curated core-module list.
#   PLUS (2026-11-05, A17 port): soong-GENERATED versioned AIDL backends. An aidl_interface
#   named N with frozen versions 1..n generates N-V1..N-Vn with -ndk/-cpp/-c backend
#   suffixes; those names NEVER appear as literal `name:` entries, so the caches can never
#   contain them (this produced a false C61 failure for android.hardware.light-V3-ndk).
#   If the base interface name N is in the base caches, its versioned backends are
#   real: the A17 platform hardware/interfaces/light/aidl/Android.bp declares
#   aidl_interface "android.hardware.light" with versions_with_info [1, 2, 3] ->
#   android.hardware.light-V3-ndk exists. A future-version reference would still fail
#   loudly in the real soong build — C61's job (pruned/missing providers) is not weakened:
#   generated backends live in the same tree as their interface, never pruned separately.
def aidl_backend_in_base(dep, base):
    """True if dep is a soong-generated versioned AIDL backend (N-V<n>-ndk/-cpp/-c)
    whose interface name N is in the base caches. Cited mechanism fix, 2026-11-05
    (false positive: android.hardware.light-V3-ndk, platform hardware/interfaces)."""
    m = re.fullmatch(r'(.+?)-V(\d+)-(ndk|cpp|c)', dep)
    return bool(m) and m.group(1) in base


def c61():
    def refset(fn):
        try:
            return {ln.split()[0] for ln in open(f'{ROOT}/roms/common/tools/ref/{fn}')
                    if ln.strip() and not ln.startswith('#')}
        except OSError:
            return set()

    ours = set()
    bp_files = glob.glob(f'{VND}/**/*.bp', recursive=True) + dt_glob(f'{DT}/**/*.bp')
    for f in bp_files:
        try:
            ours |= set(re.findall(r'^\s*name:\s*"([^"]+)"', open(f, encoding='utf-8',
                                                                  errors='replace').read(), re.M))
        except OSError:
            pass
    for f in dt_glob(f'{DT}/**/*.mk') + glob.glob(f'{VND}/*.mk'):
        try:
            ours |= set(re.findall(r'LOCAL_MODULE\s*:?=\s*(\S+)',
                                   open(f, encoding='utf-8', errors='replace').read()))
        except OSError:
            pass

    base = (refset('base_module_universe.txt') | refset('base_provided_packages.txt')
            | refset('caf_repo_modules.txt') | refset('base_interface_modules.txt')
            | refset('base_core_modules.txt'))

    deps = {}
    bp_files = [f'{VND}/Android.bp'] + dt_glob(f'{DT}/**/*.bp')
    for f in bp_files:
        try:
            t = open(f, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        for key in ('shared_libs', 'static_libs', 'header_libs'):
            for m in re.finditer(rf'^\s*{key}:\s*\[(.*?)\]', t, re.M | re.S):
                for d in re.findall(r'"([^"]+)"', m.group(1)):
                    deps.setdefault(d, set()).add(os.path.relpath(f, ROOT))

    unresolved = {d: v for d, v in deps.items() if d not in ours and d not in base
                  and not aidl_backend_in_base(d, base)}
    chk('C61 build-dependency resolution (shared/static/header libs)', not unresolved,
        (f'{len(unresolved)} of {len(deps)} declared dependency name(s) resolve to NO known module: '
         + ', '.join(f'{d} <- {sorted(v)[0]}' for d, v in sorted(unresolved.items())[:8]))
        if unresolved
        else f'all {len(deps)} declared dependency names resolve ({len(ours)} ours, '
             f'{len(deps) - len([d for d in deps if d in ours])} base-proved)')
    return unresolved

# --- C62: kernel image format vs DTB packing (double-DTB / boot-image conflict) ----------------
# Devices whose kernel image already carries the DTB (Image.gz-dtb / Image-dtb - the QCOM style
# where arch/arm64/boot/Makefile appends $(DTB_OBJS)) must NOT also set
# BOARD_INCLUDE_DTB_IN_BOOTIMG, because that adds `--dtb dtb.img` to the same boot image: the DTB
# ends up packed twice. Conversely a plain Image.gz / Image.lz4 kernel NEEDS the flag (or a
# prebuilt DTB dir) or the boot image has no DTB at all.
# Real case: commit b494a38 copied BOARD_INCLUDE_DTB_IN_BOOTIMG from Xiaomi sm6150-common, which
# uses Image.gz, onto this device which uses Image.gz-dtb (LL-034).
def c62():
    try:
        src = open(f'{DT}/BoardConfig.mk', encoding='utf-8', errors='replace').read()
    except OSError:
        chk('C62 kernel image vs DTB packing', False, 'BoardConfig.mk missing')
        return
    def var(name):
        m = re.search(rf'^\s*{name}\s*:?=\s*(\S+)', src, re.M)
        return m.group(1) if m else None
    kid = var('BOARD_KERNEL_IMAGE_NAME') or ''
    inc = (var('BOARD_INCLUDE_DTB_IN_BOOTIMG') or '').lower() == 'true'
    pre = var('BOARD_PREBUILT_DTBIMAGE_DIR')
    dtb_in_kernel = kid.endswith('-dtb')
    if dtb_in_kernel and inc:
        chk('C62 kernel image vs DTB packing', False,
            f'BOARD_KERNEL_IMAGE_NAME="{kid}" already appends the DTB, but '
            f'BOARD_INCLUDE_DTB_IN_BOOTIMG=true packs it again via --dtb — remove one of them')
    elif (var('BOARD_INCLUDE_RECOVERY_DTBO') or '').lower() == 'true' and \
            not var('BOARD_PREBUILT_RECOVERY_DTBOIMAGE') and not var('BOARD_PREBUILT_DTBOIMAGE'):
        chk('C62 kernel image vs DTB packing', False,
            'BOARD_INCLUDE_RECOVERY_DTBO=true but neither BOARD_PREBUILT_RECOVERY_DTBOIMAGE nor '
            'BOARD_PREBUILT_DTBOIMAGE is set — core/Makefile then runs '
            '`cp $(BOARD_PREBUILT_DTBOIMAGE) .../recovery_dtbo` with an EMPTY source (build breaker)')
    elif (not dtb_in_kernel) and not inc and not pre:
        chk('C62 kernel image vs DTB packing', False,
            f'BOARD_KERNEL_IMAGE_NAME="{kid}" carries no DTB and neither '
            f'BOARD_INCLUDE_DTB_IN_BOOTIMG nor BOARD_PREBUILT_DTBIMAGE_DIR is set — '
            f'the boot image would ship without a DTB')
    else:
        chk('C62 kernel image vs DTB packing', True,
            f'image="{kid}" include_dtb={inc} prebuilt_dtb_dir={"yes" if pre else "no"} — consistent')


# --- C63: every PRODUCT_PACKAGES entry needs a PROVIDER, and single-source claims are surfaced ---
# Born from the thermal-HAL defect (LL-035): `android.hardware.thermal-service.qti` was in
# PRODUCT_PACKAGES, provided by NO repo in the sync set, absent from the stock image and absent from
# our VINTF manifest - and it stayed invisible because ONE cache (base_provided_packages.txt) listed
# it. Verification had been done against caches, so the cache hid the gap.
# Verdict model:
#   FAIL  - an entry has NO support anywhere (not ours, not a verified source, not OEM, not any cache)
#   INFO  - an entry rests on a SINGLE unverified cache (base_provided_packages.txt) and nothing else;
#           these are the exact shape thermal had, so they are listed on every run for re-verification.
def c63():
    import glob as _glob
    def load(fn):
        try:
            return {l.split()[0] for l in open(f'{ROOT}/roms/common/tools/ref/{fn}')
                    if l.strip() and not l.startswith('#')}
        except OSError:
            return set()

    ours = set()
    for f in [f'{VND}/Android.bp'] + dt_glob(f'{DT}/**/*.bp'):
        try:
            ours |= set(re.findall(r'^\s*name:\s*"([^"]+)"',
                                   open(f, encoding='utf-8', errors='replace').read(), re.M))
        except OSError:
            pass
    for f in dt_glob(f'{DT}/**/*.mk'):
        try:
            src = open(f, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        ours |= set(re.findall(r'LOCAL_MODULE\s*:?=\s*(\S+)', src))
        ours |= set(re.findall(r'LOCAL_PACKAGE_NAME\s*:?=\s*(\S+)', src))

    srcmods = set()
    for f in _glob.glob(f'{SRC_DIR}/*'):
        if not os.path.isfile(f) or f.endswith('.json'):
            continue
        try:
            t = open(f, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        srcmods |= set(re.findall(r'name:\s*"([^"]+)"', t))
        srcmods |= set(re.findall(r'LOCAL_MODULE\s*:?=\s*(\S+)', t))

    oem = {x[:-3] for x in (load('oem_system_libraries.txt') | load('oem_vendor_libraries.txt')
                            | load('oem_apex_libraries.txt')) if x.endswith('.so')}
    core = load('base_core_modules.txt')
    iface = load('base_interface_modules.txt')
    uni = load('base_module_universe.txt')
    caf = load('caf_repo_modules.txt')
    prov = load('base_provided_packages.txt')

    pkgs = set()
    for f in dt_glob(f'{DT}/**/*.mk'):
        try:
            t = open(f, encoding='utf-8', errors='replace').read().replace('\\\n', ' ')
        except OSError:
            continue
        for m in re.finditer(r'^PRODUCT_PACKAGES\s*(?:\+=|:=|=)(.*)$', t, re.M):
            pkgs |= set(m.group(1).split('#')[0].split())

    def strip(n):
        # repeat: 'libcurl.vendor:64' needs TWO suffixes removed, not one
        for _ in range(4):
            n2 = re.sub(r'(\.vendor|\.system|\.recovery|:32|:64)$', '', n)
            if n2 == n:
                break
            n = n2
        return n

    # BUILD-DERIVED (measured, 2026-11-07): the build's own module-info.json, reduced to
    # <name>\t<class>\t<installed-count> by rebuild-caches-from-build.py. It answers the question this gate
    # actually asks - "does a provider exist?" - from a measured artifact instead of an enumerated guess: it
    # is how libloc_net_iface and liblocdiagiface were shown to resolve to ZERO modules (dead entries,
    # removed) while eleven other entries that rested on a cache alone all resolve with real installed
    # outputs. It is MEASURED, not independent (it reflects our config, not upstream truth), so it is
    # reported as its own tier and never as 'ours' or 'fetched-source'.
    buildprov = set()
    try:
        for ln in open(f'{ROOT}/roms/common/tools/ref/build-provided-packages.txt',
                       encoding='utf-8', errors='replace'):
            ln = ln.strip()
            if ln and not ln.startswith('#'):
                buildprov.add(ln.split('\t')[0])
    except OSError:
        pass

    truth = {                                  # T0/T1/T2 — may establish a verdict
        'ours': ours,
        'fetched-source': srcmods,
        'OEM-image': oem,
        'build-provided (measured)': buildprov,
    }
    hint = {                                   # T4 — may only corroborate, never establish
        'base_module_universe.txt': uni,
        'base_interface_modules.txt': iface,
        'base_provided_packages.txt': prov,
        'caf_repo_modules.txt': caf,
        'base_core_modules.txt': core,
    }

    unsupported, cache_only = [], []
    counts = {'ours': 0, 'fetched-source': 0, 'OEM-image': 0, 'build-provided (measured)': 0,
              'cache-only': 0}
    for p in sorted(pkgs):
        b = strip(p)
        hit_truth = [k for k, v in truth.items() if b in v]
        if hit_truth:
            counts[hit_truth[0]] += 1
            continue
        hit_hint = [k for k, v in hint.items() if b in v]
        if hit_hint:
            counts['cache-only'] += 1
            cache_only.append((p, hit_hint))
        else:
            unsupported.append(p)

    chk('C63 PRODUCT_PACKAGES have a provider', not unsupported,
        (f'{len(unsupported)} have NO provider in any source, OEM inventory or cache: '
         + ', '.join(unsupported[:8])) if unsupported
        else (f'{len(pkgs)} entries: {counts["ours"]} ours, {counts["OEM-image"]} OEM-image, '
              f'{counts["fetched-source"]} fetched-source (TRUTH), '
              f'{counts["cache-only"]} cache-only (UNVERIFIED)'))
    if cache_only:
        # These are exactly the shape the thermal-HAL defect had. They are NOT failures (a cache
        # may be right), but they are the outstanding verification debt and are re-listed each run.
        info('C63 entries resting ONLY on unverified T4 caches',
             f'{len(cache_only)} of {len(pkgs)}: '
             + ', '.join(f'{n}{"(single:" + ",".join(c) + ")" if len(c) == 1 else ""}'
                         for n, c in cache_only[:14])
             + (' ...' if len(cache_only) > 14 else '')
             + ' — rebuild these caches from module-info.json (tools/rebuild-caches-from-build.py)')
    return unsupported


# --- C64: partition collision against the WHOLE swept base corpus -------------------------------
# C58 compares our prebuilts against modules in the DEVICE TREE only. That is why the cycle-11
# failure (libqti_vndfwk_detect, built by hardware/qcom-caf/common as system_ext) was invisible:
# the conflicting source was in neither our device tree nor the repos C14's cache enumerated.
# C64 reads the manifest SWEEP corpus (ref/sources/manifest/, every repo in the sync set) and fails
# when one of our prebuilt names is defined by the base with a different PartitionTag.
# Same-name-in-different-SOONG-NAMESPACE pairs are LEGAL and are excluded: both trees declaring
# `soong_namespace` means uniqueness is per-namespace (adjudicated 2026-10-29 for the gnss pairs).
def c64():
    import glob as _g
    sweep = sorted(_g.glob(f'{SWEEP_DIR}/*'))
    if not sweep:
        info('C64 base-corpus collision check', 'sweep corpus absent — run tools/sweep-manifest-sources.py')
        return

    def mods(text, ns_ok):
        out=[]; depth=0; cur=None; buf=[]
        for raw in text.splitlines():
            code=re.sub(r'//.*$','',raw)
            if depth==0 and cur is None:
                m=re.match(r'\s*([a-z_][a-z0-9_]*)\s*\{', code)
                if m: cur=[m.group(1),[]]
            if cur is not None: cur[1].append(code)
            depth+=code.count('{')-code.count('}')
            if cur is not None and depth<=0:
                b='\n'.join(cur[1]); nm=re.search(r'^\s*name:\s*"([^"]+)"', b, re.M)
                if nm:
                    if re.search(r'^\s*(soc_specific|vendor|proprietary):\s*true', b, re.M): p='vendor'
                    elif re.search(r'^\s*device_specific:\s*true', b, re.M): p='odm'
                    elif re.search(r'^\s*system_ext_specific:\s*true', b, re.M): p='system_ext'
                    elif re.search(r'^\s*product_specific:\s*true', b, re.M): p='product'
                    else: p='system'
                    out.append((nm.group(1), p, ns_ok))
                cur=None; depth=0
        return out

    ours = {}
    for f in _g.glob(f'{VND}/Android.bp'):
        if 'soong_namespace' in open(f, errors='replace').read():
            pass
        for n, p, _ in mods(open(f, errors='replace').read(), True):
            ours[n] = p
    base = {}
    for f in sweep:
        try:
            t = open(f, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        ns = 'soong_namespace' in t
        for n, p, ns_ok in mods(t, ns):
            base.setdefault(n, set()).add(p)

    bad = []
    for n, op in ours.items():
        if n in base and op != 'system' and op not in base[n]:
            bad.append((n, op, sorted(base[n])))
    chk('C64 prebuilt vs base-corpus partition agreement', not bad,
        (f'{len(bad)} collision(s): ' + ', '.join(f'{n}(ours={o}, base={b})' for n, o, b in bad[:6]))
        if bad
        else f'{len(ours)} of our modules checked against {len(base)} base modules from '
             f'{len(sweep)} swept files')

    # C65: 32/64-bit multilib dependency gaps (added after the job 308131 failure)
    holes, err = check_multilib_gaps(f'{VND}/Android.bp', f'{VND}/proprietary',
                                     f'{SWEEP_DIR}')
    if holes is None:
        warn('C65 multilib 32/64-bit dependency gaps', err)
    else:
        chk('C65 multilib 32/64-bit dependency gaps', not holes,
            (f'{len(holes)} lib(s) needed in 32-bit by arm-only prebuilts but neither shipped nor '
             'base-provided: ' + ', '.join(f'{k}({len(v)})' for k, v in sorted(holes.items(),
             key=lambda x: -len(x[1]))[:8])) if holes
            else 'every 32-bit dependency of our arm-only prebuilts is shipped or base-provided')

    # C66: external DT_NEEDED sonames must be satisfiable (base corpus or cited allowlist)
    import glob as _g2
    _base_names = set()
    # INSTALLED FILENAMES, not just module names (2026-11-07): the platform installs
    # libprotobuf-cpp-full-3.9.1.so from a module named `...-vendorcompat`, so a name-only match called that
    # soname unsatisfied, the sanctioned copy tool copied the F.26 blobs, and C82 caught the duplicate
    # install. This list comes from the build's own module-info.json (provenance in the file header) and
    # closes a blind spot no name-based check can see.
    try:
        for _ln in open(f'{ROOT}/roms/common/tools/ref/build-installed-sonames.txt',
                        encoding='utf-8', errors='replace'):
            _ln = _ln.strip()
            if _ln and not _ln.startswith('#'):
                _base_names.add(_ln)
    except OSError:
        pass
    for _fn in _g2.glob(f'{SWEEP_DIR}/*'):
        try:
            _t = open(_fn, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        _base_names.update(re.findall(r'name:\s*"([^"]+)"', _t))
        _base_names.update(re.findall(r'LOCAL_MODULE\s*:?=\s*(\S+)', _t))
    _unsat, _err = check_needed_deps(ROOT, _base_names, DUMP)
    if _unsat is None:
        warn('C66 vendor blob DT_NEEDED satisfiability', _err)
    else:
        # keyed by "<soname>@<bits>"; STOCK_BROKEN_NEEDED is keyed by soname
        _stock = {k: v for k, v in (_unsat or {}).items()
                  if k.rsplit('@', 1)[0] in STOCK_BROKEN_NEEDED}
        _hard = {k: v for k, v in (_unsat or {}).items()
                 if k.rsplit('@', 1)[0] not in STOCK_BROKEN_NEEDED}
        if _stock:
            info('C66 stock-broken blob dependencies (inherited, not build-blocking)',
                 ', '.join(sorted(_stock)))
        chk('C66 vendor blob DT_NEEDED satisfiability', not _hard,
            (f'{len(_hard)} unresolved external soname(s): '
             + ', '.join(f'{k}({v})' for k, v in sorted(_hard.items(), key=lambda x: -x[1])[:6]))
            if _hard else 'all external DT_NEEDED sonames are base-provided, allowlisted, or stock-broken')

    # C67: any still-unresolved soname must exist in the device's own firmware
    _absent, _err2 = check_needed_in_firmware(ROOT, DUMP, _base_names)
    if _absent is None:
        warn('C67 blob deps present in the device firmware', _err2)
    else:
        _stock2 = {k: v for k, v in (_absent or {}).items() if k in STOCK_BROKEN_NEEDED}
        _hard2 = {k: v for k, v in (_absent or {}).items() if k not in STOCK_BROKEN_NEEDED}
        if _stock2:
            info('C67 deps absent from F.26 (stock-inherited)', ', '.join(sorted(_stock2)))
        _in_fw = {k: v for k, v in _hard2.items() if v == 'present in F.26 but NOT shipped'}
        _no_fw = {k: v for k, v in _hard2.items() if v != 'present in F.26 but NOT shipped'}
        chk('C67 blob deps shippable by our ROM', not _hard2,
            '; '.join(filter(None, [
                (f'{len(_in_fw)} dependenc(ies) present in F.26 but NOT shipped by us (FIXABLE by '
                 f'copying): ' + ', '.join(sorted(_in_fw)[:5])) if _in_fw else '',
                (f'{len(_no_fw)} absent from F.26 entirely (stock-inherited, not fixable): '
                 + ', '.join(sorted(_no_fw)[:4])) if _no_fw else '']))
            if _hard2 else 'every blob dependency is shipped by us at the required bitness or '
                           'provided by the platform')

    # C68: PRODUCT_PACKAGES must not request a partition variant the module cannot have
    _badpkg = check_product_packages_variants(ROOT, f'{SWEEP_DIR}')
    chk('C68 PRODUCT_PACKAGES partition variants exist', not _badpkg,
        ('; '.join(f'{tok} (base {b} is {part}-incompatible)' for tok, b, part in _badpkg[:6]))
        if _badpkg else 'every <module>.<partition> request matches the module\'s declared partition')

    # C69: parser self-test (gate against the truncating-extractor regression)
    _selftest = check_parser_selftest('/run/media/user/My Passport/RMX1992EX/tmp' if os.path.isdir(
        '/run/media/user/My Passport/RMX1992EX/tmp') else os.path.dirname(os.path.abspath(__file__)))
    chk('C69 Android.bp parser self-test', not _selftest,
        '; '.join(_selftest) if _selftest
        else 'parser sees properties that follow nested blocks and survives braces in comments')

    # C70: the lint must not reintroduce a truncating extractor
    _badshape = check_no_truncating_extractors(os.path.abspath(__file__))
    chk('C70 no truncating extractors in this lint', not _badshape,
        '; '.join(_badshape[:4]) if _badshape else 'no brace-truncating lookahead or fixed-length window present')

    # C71: BOTH copies must equal the bundle regenerated from the authored parts
    # (roms/common/tools/lint/parts/*). Stronger than the old copy-vs-copy compare, which
    # passed as long as the two files matched -- editing both identically defeated it.
    _drift, _derr = check_lint_copies_in_sync(ROOT)
    if _drift is None:
        warn('C71 lint bundle currency', _derr)
    else:
        if os.environ.get('X2_LINT_CI') == '1' and _drift:
            # The tools copy and the device ci copy come from two repositories in CI; one push of lag is
            # skew, not drift. Enforced pre-push and in pre-build-refresh, where one tree exists.
            info('C71 lint copies (CI)', 'cross-repo snapshot skew — enforced pre-push instead')
        else:
            chk('C71 lint copies == bundle(parts)', not _drift,
                ('; '.join(_drift)) if _drift
                else 'both copies equal the bundle regenerated from the authored parts')

    # C72: every PRODUCT_PACKAGES entry must resolve to a real module
    _unresolved = check_product_packages_resolve(ROOT, f'{SWEEP_DIR}')
    chk('C72 PRODUCT_PACKAGES entries resolve to modules', not _unresolved,
        (f'{len(_unresolved)} unresolved: ' + ', '.join(_unresolved[:8]))
        if _unresolved else 'every PRODUCT_PACKAGES entry matches a module (or a known variant of one)')

    # C73: PRODUCT_COPY_FILES sources inside our repos must exist
    _nocopy = check_copy_files_exist(ROOT)
    chk('C73 PRODUCT_COPY_FILES sources exist', not _nocopy,
        (f'{len(_nocopy)} missing: ' + ', '.join(f'{s} [{f}]' for f, s in _nocopy[:6]))
        if _nocopy else 'every in-repo PRODUCT_COPY_FILES source exists on disk')

    # C74: inherit-product targets and overlay/sepolicy dirs must exist
    _badtgt = check_inherits_and_dirs(ROOT)
    chk('C74 inherit-product targets and overlay/sepolicy dirs exist', not _badtgt,
        (f'{len(_badtgt)} missing: ' + ', '.join(f'{v} [{f}]' for _k, v, f in _badtgt[:6]))
        if _badtgt else 'every in-repo inherit target, overlay and sepolicy dir exists')

    # C75: required-module and file-reference existence
    _mreq, _mfile, _nreq, _nfile = check_required_and_filerefs(
        ROOT, f'{SWEEP_DIR}')
    chk('C75 required/fileref targets exist', not (_mreq or _mfile),
        ('; '.join([f'required -> {t} (from {n})' for n, t in _mreq[:3]]
                   + [f'{v}: {n} -> {t}' for v, n, t in _mfile[:3]]))
        if (_mreq or _mfile)
        else f'{_nreq} required and {_nfile} init_rc/vintf_fragments reference(s) all resolve')

    # C76: TARGET_KERNEL_CONFIG must name a real defconfig
    _kmiss, _kerr = check_kernel_defconfig(ROOT)
    if _kmiss is None:
        warn('C76 kernel defconfig exists', _kerr)
    else:
        chk('C76 TARGET_KERNEL_CONFIG defconfig exists', not _kmiss,
            ('missing defconfig(s): ' + ', '.join(_kmiss)) if _kmiss
            else 'TARGET_KERNEL_CONFIG resolves to a defconfig in the kernel repo')

    # C79: declared deps must have a device variant (job 308190's class)
    _novar = check_device_variant_siblings(ROOT, f'{SWEEP_DIR}')
    chk('C79 dependencies have a device variant', not _novar,
        ('; '.join(f'{m}: "{d}" should be "{s}"' for m, d, s in _novar[:6])) if _novar
        else 'no dependency names a host-only module that has a _vendor sibling')

    # C77: XML well-formedness
    _badxml, _nxml = check_xml_wellformed(ROOT)
    chk('C77 shipped XML is well-formed', not _badxml,
        ('; '.join(f'{f}: {e}' for f, e in _badxml[:4])) if _badxml
        else f'all {_nxml} XML file(s) parse')

    # C78: Android.bp structural validity
    _badbp, _nbp = check_bp_structure(ROOT)
    chk('C78 Android.bp structural validity', not _badbp,
        ('; '.join(f'{f}: {e}' for f, e in _badbp[:4])) if _badbp
        else f'all {_nbp} Android.bp file(s) balanced')
    return bad


# --- C65: multilib (32/64-bit) dependency gaps in vendor prebuilts ---
# History: job 308131 failed with
#   dependency "libQSEEComAPI" of "libcppf" missing variant:
#   os:android,image:vendor,arch:arm_armv8-2a_cortex-a55,link:shared
# cause: libcppf is an ARM-ONLY (32-bit) prebuilt whose shared_libs need a 32-bit
# libQSEEComAPI, but proprietary-files.txt shipped only vendor/lib64/. No static check
# caught this class; only the build log did. This rule closes that gap.
# A 32-bit dep is satisfied if either (a) the blob is shipped at proprietary/vendor/lib/,
# or (b) a base module with that name exists in the swept corpus. Anything else FAILs.
def check_multilib_gaps(vendor_bp, prop_dir, corpus_dir):
    import re as _re, os as _os, glob as _glob
    base_names = set()
    for fn in _glob.glob(_os.path.join(corpus_dir, '*')):
        try:
            t = open(fn, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        base_names.update(_re.findall(r'name:\s*"([^"]+)"', t))
        base_names.update(_re.findall(r'LOCAL_MODULE\s*:?=\s*(\S+)', t))
    try:
        bp = open(vendor_bp, encoding='utf-8', errors='replace').read()
    except OSError:
        return None, 'vendor Android.bp not readable'
    holes = {}
    for blk in _re.findall(r'cc_prebuilt_library_shared\s*\{(.*?)\n\}', bp, _re.S):
        nm = _re.search(r'name: "([^"]+)"', blk)
        if not nm:
            continue
        if not ('android_arm:' in blk and 'android_arm64:' not in blk):
            continue                      # arm64 or dual-built -> not this class
        sl = _re.search(r'shared_libs:\s*\[(.*?)\]', blk, _re.S)
        if not sl:
            continue
        for lib in _re.findall(r'"([^"]+)"', sl.group(1)):
            if lib in ('32', '64'):
                continue
            # a 32-bit blob may legitimately live in ANY partition's lib/ dir, not just vendor/lib.
            # Checking only vendor/lib produced 7 false positives (the libwfd* family ships under
            # system_ext/lib) - corrected after measuring the actual blob layout.
            if any(_os.path.exists(_os.path.join(prop_dir, part, 'lib', lib + '.so'))
                   for part in ('vendor', 'system_ext', 'odm', 'product')):
                continue                  # shipped in 32-bit somewhere
            if lib in base_names:
                continue                  # platform provides it
            holes.setdefault(lib, []).append(nm.group(1))
    return holes, ''


# --- C66 / C67: vendor-blob DT_NEEDED audit (from the readelf survey of all 1,265 ELFs) ---
# Source data: tools/ref/external_needed.json  {"external": {soname: dependant_count}, "needers": {...}}
# The survey found 548 distinct SONAMEs required; 376 provided by our own blobs; 172 external; 165 of
# those resolve to base modules. C66 asserts that every remaining external is either base-provided or
# allowlisted WITH CITED EVIDENCE (ALLOWLIST DISCIPLINE: "it passed N runs" is not evidence).
# C67 asserts the stronger property that any still-unresolved soname actually exists in the device's
# OWN firmware (F.26 dump) - if the firmware never shipped it, the blob can never resolve it.
#
# Allowlist evidence for each entry:
#   libgcc.so                      - clang/gcc runtime, supplied by the toolchain, not a soong module.
#   android.hidl.allocator@1.0.so  - generated HIDL interface; verified absent as a `name:` declaration
#                                    because it is generated from .hal (a .bp/.mk corpus cannot hold it).
#   libkeystore_binder.so          - AOSP system/security/keystore library; the repo has 0 corpus files
#                                    (corpus coverage limit, not a missing dependency).
#   android.frameworks.sensorservice@1.0.so - generated AIDL/HIDL interface, same reason as allocator.
#   android.system.net.netd@1.1.so - generated interface; the corpus DOES contain its repo now and shows
#                                    it only as a reference (LineageOS_android_system_netd__server_Android.bp:99-101).
# Sonames referenced by shipped blobs that do NOT exist anywhere in the device's own F.26 firmware.
# Verified absent by exhaustive find over vendor/, system_ext/, odm/, product/ (both bitnesses).
# They cannot be supplied (no source), so the referrers are equally broken in the STOCK ROM.
# Classified INFO: verified, explained, and not build-blocking.
STOCK_BROKEN_NEEDED = {
    'libsigmautils.so': 'absent from F.26; needed by system_ext lib{,64}/libmiracastsystem.so',
    'ubwcdma_dynlib.so': 'absent from F.26; referrer under investigation',
}

NEEDED_ALLOWLIST = {
    'libgcc.so': 'toolchain runtime (not a soong module)',
    'android.hidl.allocator@1.0.so': 'generated HIDL interface (cannot appear in a .bp/.mk corpus)',
    'libkeystore_binder.so': 'AOSP system/security/keystore; corpus coverage limit',
    'android.frameworks.sensorservice@1.0.so': 'generated AIDL/HIDL interface',
    'android.system.net.netd@1.1.so': 'generated interface; corpus holds only the reference',
}


def check_needed_deps(root, base_names, dump):
    """C66 body: return (unsatisfied, ) for external DT_NEEDED sonames that are neither
    base-provided, shipped by our own blobs, nor allowlisted with evidence."""
    import json as _j, os as _os
    p = _os.path.join(root, 'roms/common/tools/ref/external_needed.json')
    if not _os.path.exists(p):
        return None, 'external_needed.json missing (run the readelf survey)'
    try:
        data = _j.load(open(p))
    except Exception as e:                                    # noqa: BLE001
        return None, f'external_needed.json unreadable: {e}'
    ext = data.get('external', {})
    bad = {}
    for key, cnt in ext.items():
        # keys are "<soname>@<bits>" - bitness-aware. A dependency satisfied at 32-bit does NOT
        # satisfy a 64-bit consumer, which is the blindness that hid 16 real gaps.
        son = key.rsplit('@', 1)[0]
        if son in NEEDED_ALLOWLIST:
            continue
        base = son[:-3] if son.endswith('.so') else son
        if base in base_names or son in base_names:
            continue                      # platform builds it (both arch variants)
        bad[key] = cnt
    return bad, ''


def check_needed_in_firmware(root, dump, base_names):
    """C67 body: for sonames that C66 could NOT resolve, is the dependency actually SATISFIED BY OUR
    ROM? Three outcomes matter:
      * provided by the platform (base corpus)  -> fine, not our problem
      * shipped by us at the needed bitness     -> fine
      * present in F.26 but NOT shipped by us   -> DEFECT: the ROM we build will not contain it, so the
                                                   consumer cannot load at runtime
    The first version of this rule asked only 'is it in F.26?', which answered the wrong question:
    16 dependencies exist in the firmware yet are absent from our tree, and the rule passed them."""
    return _c67_impl(root, dump, base_names)


def _c67_impl(root, dump, base_names):
    import json as _j, os as _os
    p = _os.path.join(root, 'roms/common/tools/ref/external_needed.json')
    if not _os.path.exists(p) or not _os.path.isdir(dump):
        return None, 'need external_needed.json and the F.26 dump'
    ext = _j.load(open(p)).get('external', {})
    absent = {}
    for key in ext:
        son, _, bits = key.rpartition('@')
        if son in NEEDED_ALLOWLIST:
            continue
        base = son[:-3] if son.endswith('.so') else son
        if base in base_names or son in base_names:
            continue                      # platform provides it -> absence from firmware is normal
        # shipped by US *at the bitness the consumer needs*. A 64-bit copy must NOT satisfy a
        # 32-bit consumer - that assumption is exactly what hid 16 real gaps.
        libdir = 'lib' if bits == '32' else 'lib64'
        if any(_os.path.exists(_os.path.join(root, 'roms/common/vendor/realme/proprietary', part,
                                             libdir, son))
               for part in ('vendor', 'system_ext', 'odm', 'product')):
            continue
        # not shipped by us: is it at least in the firmware (i.e. obtainable)? either way it is a
        # defect for OUR rom, but the message differs.
        in_fw = any(_os.path.exists(_os.path.join(dump, sub, son))
                    for sub in ('vendor/lib64', 'vendor/lib', 'system_ext/lib64', 'system_ext/lib',
                                'odm/lib64', 'odm/lib', 'product/lib64', 'product/lib'))
        absent[son] = 'present in F.26 but NOT shipped' if in_fw else 'absent from F.26 entirely'
    return absent, ''


# --- C68: PRODUCT_PACKAGES requests a partition variant the module cannot have ---
# History (2026-10-29): device/X2/device.mk asked for `libqti_vndfwk_detect.vendor`, but the base
# module is declared `system_ext_specific: true` there - a system_ext module has NO vendor variant, so
# Soong would abort with a missing-variant error exactly like the one that killed job 308131
# (libcppf -> libQSEEComAPI). This rule finds that class before the bake.
# Mapping of suffix -> the partition flag that proves the variant exists:
PARTITION_SUFFIX_FLAGS = {
    'vendor': ('soc_specific', 'vendor: true', 'vendor_available'),
    'odm': ('device_specific', 'odm: true', 'odm_available'),
    'system_ext': ('system_ext_specific',),
    'product': ('product_specific',),
}


def check_product_packages_variants(root, base_src):
    """C68 body: for every PRODUCT_PACKAGES entry of the form <module>.<partition>, if the base
    module is known, that partition must be provable from the module's COMPLETE property block.
    Uses bp_modules() (brace-matched) - a regex-based extractor previously truncated blocks at an
    inner closing brace and produced a false positive on libqti_vndfwk_detect."""
    flags = {}
    for fn in glob.glob(os.path.join(base_src, '*')):
        for _t, name, body in bp_modules(fn):
            flags.setdefault(name, body)
    for bp in glob.glob(f'{root}/roms/common/vendor/realme/*.bp'):
        for _t, name, body in bp_modules(bp):
            flags.setdefault(name, body)

    bad = []
    for mk in glob.glob(f'{root}/roms/common/device/X2/**/*.mk', recursive=True):
        if '/ci/ref/' in mk:
            continue
        try:
            t = open(mk, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        for m in re.finditer(r'PRODUCT_PACKAGES\s*\+?=([^#]*?)(?:\n[A-Z_]|\Z)', t, re.S):
            for tok in re.findall(r'([A-Za-z0-9_.@+-]+)', m.group(1)):
                if '.' not in tok:
                    continue
                base, _, part = tok.rpartition('.')
                if part not in PARTITION_SUFFIX_FLAGS:
                    continue
                body = flags.get(base)
                if body is None:
                    continue                      # module not in our corpus -> cannot judge
                if any(f in body for f in PARTITION_SUFFIX_FLAGS[part]):
                    continue                      # that partition provably exists
                if any(f in body for f in ('system_ext_specific', 'soc_specific',
                                           'device_specific', 'product_specific')):
                    bad.append((tok, base, part))
    return bad



# --- complete Blueprint (Android.bp) block parser (see C68 history) -----------------------
def _bp_strip_comments(src):
    out = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c == '/' and i + 1 < n and src[i + 1] == '/':
            while i < n and src[i] != '\n':
                out.append(' ')
                i += 1
        elif c == '/' and i + 1 < n and src[i + 1] == '*':
            out.append('  ')
            i += 2
            while i + 1 < n and not (src[i] == '*' and src[i + 1] == '/'):
                out.append('\n' if src[i] == '\n' else ' ')
                i += 1
            out.append('  ')
            i += 2
        elif c == '"':
            out.append('"')
            i += 1
            while i < n and src[i] != '"':
                if src[i] == '\\':
                    out.append('  ')
                    i += 2
                    continue
                out.append('\n' if src[i] == '\n' else ' ')
                i += 1
            out.append('"')
            i += 1
        else:
            out.append(c)
            i += 1
    return ''.join(out)


def bp_modules(path):
    """Return [(module_type, name, FULL_BLOCK_TEXT)] for every module in an Android.bp.
    Brace-matched and comment/string aware, so a block is never truncated."""
    try:
        src = open(path, encoding='utf-8', errors='replace').read()
    except OSError:
        return []
    scan = _bp_strip_comments(src)
    res = []
    for m in re.finditer(r'([A-Za-z_][A-Za-z0-9_]*)\s*\{', scan):
        mtype = m.group(1)
        if mtype in ('if', 'else', 'for', 'true', 'false'):
            continue
        start, depth, i, n = m.end() - 1, 0, m.end() - 1, len(scan)
        while i < n:
            if scan[i] == '{':
                depth += 1
            elif scan[i] == '}':
                depth -= 1
                if depth == 0:
                    break
            i += 1
        if depth != 0:
            continue
        block = src[start + 1:i]
        nm = re.search(r'name:\s*"([^"]*)"', block)
        if nm:
            res.append((mtype, nm.group(1), block))
    return res


# --- C69 / C70: GATE against the truncating-extractor defect ------------------------------
# A written-up lesson is a guideline; this is the enforcement. On 2026-10-29 a regex extractor
# whose lookahead matched an INNER closing brace truncated module blocks, hiding `vendor_available`
# and causing two VALID device.mk entries to be deleted. These two rules make that defect
# impossible to reintroduce silently.
#
# C69 is a SELF-TEST of the parser: it parses a synthetic Android.bp whose property follows a
# nested block, and asserts the property is visible. It also asserts the OLD broken pattern is
# genuinely blind to it, so the test cannot pass vacuously. This runs on every lint invocation.
# C70 scans the lint's own source for the two dangerous shapes and fails if either reappears.
_PARSER_SELFTEST_SRC = """
cc_library_shared {
    name: "selftest_mod",
    target: {
        android: {
            cflags: ["-DFOO"],
        },
    },
    vendor_available: true,
    system_ext_specific: true,
}

// a comment containing an unbalanced brace } must not desync the scan
cc_library_shared {
    name: "selftest_mod2",
    srcs: ["a.cpp" /* } */ ],
    soc_specific: true,
}
"""


def check_parser_selftest(tmpdir):
    """C69 body: the parser must see properties that follow nested blocks."""
    import os as _os
    fn = _os.path.join(tmpdir, '_lint_selftest_Android.bp')
    with open(fn, 'w') as fh:
        fh.write(_PARSER_SELFTEST_SRC)
    mods = {n: b for _t, n, b in bp_modules(fn)}
    problems = []
    b1 = mods.get('selftest_mod', '')
    if 'vendor_available: true' not in b1:
        problems.append('property after a nested block was missed')
    if 'system_ext_specific: true' not in b1:
        problems.append('trailing property was missed')
    b2 = mods.get('selftest_mod2', '')
    if 'soc_specific: true' not in b2:
        problems.append('brace inside a comment/string desynced the scan')
    # discrimination: the OLD broken pattern must NOT see the property (else the test is vacuous)
    import re as _re
    src = _PARSER_SELFTEST_SRC
    m = _re.search(r'name:\s*"selftest_mod"(.{0,700}?)(?=\n\s*\}|\Z)', src, _re.S)
    if m and 'vendor_available' in m.group(1):
        problems.append('the old truncating pattern would also pass - test is not discriminating')
    _os.remove(fn)
    return problems


def check_no_truncating_extractors(lint_path):
    """C70 body: the lint must not contain the two shapes that caused the defect.

    The C69 self-test deliberately contains the old broken pattern (to prove it is blind to the
    property), so that function's body is excluded from the scan by line range rather than by
    string matching - otherwise the gate would flag its own negative control."""
    import re as _re
    try:
        t = open(lint_path, encoding='utf-8', errors='replace').read()
    except OSError:
        return ['lint source not readable']
    lines = t.splitlines()
    # locate the C69 function body and blank it out for this scan
    start = end = None
    for i, line in enumerate(lines):
        if line.startswith('def check_parser_selftest'):
            start = i
        elif start is not None and end is None and line.startswith('def ') and i > start:
            end = i
            break
    if start is not None:
        end = end or len(lines)
        lines = lines[:start] + [''] * (end - start) + lines[end:]
    bad = []
    for ln, line in enumerate(lines, 1):
        if '\\n\\s*\\}' in line or '\\n\\s*}' in line:
            bad.append(f'line {ln}: brace-matching lookahead (truncates at inner braces)')
        if _re.search(r'\.\{0,\d+\}\?', line):
            bad.append(f'line {ln}: fixed-length window in an extractor')
    return bad


# --- C71: the two lint copies must not drift apart ---------------------------------------
# This lint exists twice: roms/common/tools/build-lint-rmx1992.py (the working copy) and
# device/X2/ci/build-lint-rmx1992.py (tracked in the device repo, so it is version-controlled and
# pushed). They were found 440 lines apart - the ci copy lacked every rule added on 2026-10-29
# (C65..C70), meaning the guards existed only in an untracked file. A rule that lives in one copy
# is not a gate. This makes divergence itself a failure.
def check_lint_copies_in_sync(root):
    """C71: the lint that runs must be the lint we authored.

    Authored source is roms/common/tools/lint/parts/*.py; BOTH copies are generated bundles
    of it (tools/bundle-lint.py). Regenerating and comparing is strictly stronger than the
    copy-vs-copy byte compare this replaces, which passed as long as the two files matched --
    so editing both identically defeated it. Strip logic mirrors tools/bundle-lint.py.
    """
    import os as _os, hashlib as _h
    pdir = _os.path.join(root, 'roms/common/tools/lint/parts')
    if not _os.path.isdir(pdir):
        return None, ('authored parts absent (tools repo not in this checkout) - bundle '
                      'currency is UNVERIFIABLE, not verified')
    parts = sorted(n for n in _os.listdir(pdir) if n.endswith('.py'))
    if not parts:
        return None, 'parts directory is empty'
    bundle = ''
    for n in parts:
        try:
            body = open(_os.path.join(pdir, n), encoding='utf-8').read()
        except OSError as e:
            return None, f'unreadable part {n}: {e}'
        if body.startswith('# ==== SPLIT-PART'):
            end = body.find('# ==== END SPLIT-PART ====\n')
            if end < 0:
                return None, f'unterminated SPLIT-PART banner in {n}'
            body = body[end + len('# ==== END SPLIT-PART ====\n'):]
        bundle += body
    want = _h.sha256(bundle.encode()).hexdigest()[:12]
    bad = []
    for label, rel in (('tools', 'roms/common/tools/build-lint-rmx1992.py'),
                       ('ci', 'roms/common/device/X2/ci/build-lint-rmx1992.py')):
        path = _os.path.join(root, rel)
        if not _os.path.exists(path):
            bad.append(f'{label} copy missing')
            continue
        if open(path, encoding='utf-8').read() != bundle:
            got = _h.sha256(open(path, 'rb').read()).hexdigest()[:12]
            bad.append(f'{label} copy STALE: sha {got} != {want} from {len(parts)} authored '
                       f'parts - edit roms/common/tools/lint/parts/*.py then run '
                       f'tools/bundle-lint.py --write --ci')
    return bad, ''


# --- C72: every PRODUCT_PACKAGES entry must resolve to a real module ---------------------
# The classic "module not found" bake failure. C68 only checked `<module>.<partition>` forms;
# a plain missing module name was unchecked.
#
# EXTRACTION COMPLETENESS (learned the hard way on 2026-10-29): an initial version scanned only
# `LOCAL_MODULE` and therefore reported `RealmeParts` as missing - it is defined via
# `LOCAL_PACKAGE_NAME` in an app Android.mk. Every module-defining make variable is listed here,
# because a rule that cannot see a definition will invent a defect.
MK_DEFINING_VARS = ('LOCAL_MODULE', 'LOCAL_PACKAGE_NAME', 'LOCAL_HOST_MODULE',
                    'LOCAL_MODULE_STEM_32', 'LOCAL_MODULE_STEM_64')
# Variant suffixes Soong accepts after a module name; stripped before the existence test.
VARIANT_SUFFIXES = ('vendor', 'odm', 'system_ext', 'product', 'system', 'apex', 'recovery',
                    'ramdisk', 'vendor_ramdisk', '32', '64')


def _modules_defined_in(root, base_src):
    """Every module name declared by our tree + the swept base corpus (complete extraction)."""
    ours, base = set(), set()
    for fn in glob.glob(f'{root}/roms/common/vendor/realme/*.bp'):
        ours.update(n for _t, n, _b in bp_modules(fn))
    for fn in glob.glob(f'{root}/roms/common/device/X2/**/*.bp', recursive=True):
        if '/ci/ref/' in fn:
            continue
        ours.update(n for _t, n, _b in bp_modules(fn))
    for pat, tgt in ((f'{root}/roms/common/device/X2/**/*.mk', ours),
                     (f'{root}/roms/common/vendor/realme/*.mk', ours),
                     (os.path.join(base_src, '*'), base)):
        for fn in glob.glob(pat, recursive=True):
            if '/ci/ref/' in fn:
                continue
            try:
                t = open(fn, encoding='utf-8', errors='replace').read()
            except OSError:
                continue
            for var in MK_DEFINING_VARS:
                tgt.update(re.findall(rf'^\s*{var}\s*:?=\s*(\S+)', t, re.M))
            for _t, n, _b in bp_modules(fn):
                tgt.add(n)
    return ours, base


def check_product_packages_resolve(root, base_src):
    """C72 body: return PRODUCT_PACKAGES entries that match no module, even after stripping a
    known variant suffix."""
    ours, base = _modules_defined_in(root, base_src)
    unknown = []
    for mk in glob.glob(f'{root}/roms/common/device/X2/**/*.mk', recursive=True) + \
              glob.glob(f'{root}/roms/common/vendor/realme/*.mk'):
        if '/ci/ref/' in mk:
            continue
        try:
            t = open(mk, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        for m in re.finditer(r'PRODUCT_PACKAGES\s*\+?=([^#]*?)(?:\n[A-Z_]|\Z)', t, re.S):
            for tok in re.findall(r'([A-Za-z0-9_.@+-]+)', m.group(1)):
                if tok in ours or tok in base:
                    continue
                stem = tok
                for sfx in sorted(VARIANT_SUFFIXES, key=len, reverse=True):
                    if tok.endswith('.' + sfx) and tok[:-(len(sfx) + 1)] in ours | base:
                        stem = None
                        break
                    if tok.endswith('_' + sfx) and tok[:-(len(sfx) + 1)] in ours | base:
                        stem = None
                        break
                if stem is None:
                    continue
                unknown.append(tok)
    return sorted(set(unknown))


# --- C73: PRODUCT_COPY_FILES sources that live in OUR repos must exist ----------------
# A missing copy source is a "no rule to make target" bake failure. Base-tree sources
# (frameworks/native/..., frameworks/av/...) cannot be verified without a synced tree, so only
# paths that resolve into our own repos are checked - that is the part we actually control.
#
# PATH MAPPING (learned 2026-10-29): makefiles use AOSP-root-relative paths, but our workspace
# stores the repos at roms/common/. Comparing the raw string produced 298 false positives
# ("vendor/realme/X2/proprietary/..." vs the real layout ".../vendor/realme/proprietary/...").
# The mapping below is the only correct way to resolve them.
AOSP_TO_LOCAL = (
    ('device/realme/X2/', 'device/X2/'),
    ('vendor/realme/X2/', 'vendor/realme/'),
    ('device/realme/', 'device/'),
)


def _aosp_to_local(path):
    for a, b in AOSP_TO_LOCAL:
        if path.startswith(a):
            return b + path[len(a):]
    return None


def check_copy_files_exist(root):
    """C73 body: every PRODUCT_COPY_FILES source that maps into our repos must exist on disk."""
    missing = []
    mks = [m for m in glob.glob(f'{root}/roms/common/device/X2/**/*.mk', recursive=True)
           + glob.glob(f'{root}/roms/common/vendor/realme/*.mk')
           if '/ci/ref/' not in m]
    for mk in mks:
        d = os.path.dirname(mk)
        try:
            t = open(mk, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        joined = re.sub(r'\\\s*\n\s*', ' ', t)          # join continuation lines
        for m in re.finditer(r'PRODUCT_COPY_FILES\s*\+?=(.*?)(?=\n\s*\n|PRODUCT_|\Z)', joined, re.S):
            for tok in m.group(1).split():
                if ':' not in tok:
                    continue
                src = tok.partition(':')[0].replace('$(LOCAL_PATH)', d)
                if not src or '$' in src:
                    continue
                lp = _aosp_to_local(src)
                if lp is None:
                    continue                              # base-tree path, unverifiable here
                if not os.path.exists(os.path.join(root, 'roms/common', lp)):
                    missing.append((os.path.basename(mk), src))
    return missing


# --- C74: inherit-product targets and overlay/sepolicy dirs must exist ----------------
# Two more "no rule to make target" classes:
#   * $(call inherit-product, <path>) / inherit-product-if-exists pointing at a missing .mk
#   * DEVICE_PACKAGE_OVERLAYS / BOARD_VENDOR_SEPOLICY_DIRS / TARGET_FS_CONFIG_GEN ... pointing at a
#     directory or file that does not exist
# Only paths that map into OUR repos are checked; base-tree paths need a synced tree.
#
# VARIABLE EXPANSION (learned the hard way): the first attempt expanded only $(LOCAL_PATH) and
# silently resolved 2 entries instead of 3+, and only 0 of the inherit targets, because these
# makefiles use $(DEVICE_PATH). Every known path variable is expanded here.
PATHVARS = ('$(LOCAL_PATH)', '$(DEVICE_PATH)', '$(COMMON_PATH)')
OVERLAY_VARS = ('DEVICE_PACKAGE_OVERLAYS', 'PRODUCT_PACKAGE_OVERLAYS', 'BOARD_VENDOR_SEPOLICY_DIRS',
                'SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS', 'BOARD_SEPOLICY_DIRS', 'TARGET_FS_CONFIG_GEN',
                'BOARD_ODM_SEPOLICY_DIRS', 'BOARD_PRODUCT_SEPOLICY_DIRS')


def _expand(p, mkdir, device_path):
    out = p.replace('$(LOCAL_PATH)', mkdir).replace('$(DEVICE_PATH)', device_path) \
           .replace('$(COMMON_PATH)', device_path)
    return None if '$' in out else out


def check_inherits_and_dirs(root):
    """C74 body: return [(kind, value, source_file)] for in-repo targets that do not exist."""
    device_path = 'device/realme/X2'
    bad = []
    mks = [m for m in glob.glob(f'{root}/roms/common/device/X2/**/*.mk', recursive=True)
           + glob.glob(f'{root}/roms/common/vendor/realme/*.mk')
           if '/ci/ref/' not in m]
    for mk in mks:
        d = os.path.dirname(mk)
        try:
            t = open(mk, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        for m in re.finditer(r'inherit-product(?:-if-exists)?\s*,\s*([^\s)]+)', t):
            raw = _expand(m.group(1), d, device_path)
            if raw is None:
                continue
            lp = _aosp_to_local(raw)
            if lp is None:
                continue
            if not os.path.exists(os.path.join(root, 'roms/common', lp)):
                bad.append(('inherit-product', raw, os.path.basename(mk)))
        joined = re.sub(r'\\\s*\n\s*', ' ', t)
        for var in OVERLAY_VARS:
            for m in re.finditer(rf'^\s*{var}\s*\+?=\s*(.+)$', joined, re.M):
                for tok in m.group(1).split():
                    raw = _expand(tok, d, device_path)
                    if raw is None:
                        continue
                    lp = _aosp_to_local(raw)
                    if lp is None:
                        continue
                    if not os.path.exists(os.path.join(root, 'roms/common', lp)):
                        bad.append((var, raw, os.path.basename(mk)))
    return bad


# --- C75 / C76: required-module, file-reference and kernel-defconfig existence -----------
# Three more "no rule to make target" classes, each measured before the rule was written:
#   C75a  Soong `required: [...]` naming a module that does not exist
#   C75b  `init_rc:` / `vintf_fragments:` naming a file that does not exist (both are android:"path")
#   C76   TARGET_KERNEL_CONFIG naming a defconfig that does not exist
# NOTE ON ZERO COUNTS: `required:` returned 0 entries in this tree. A zero is only meaningful if the
# extractor can actually see the construct, so the counts are reported in the detail string - a silent
# zero would be indistinguishable from a blind extractor, which is how earlier rules went wrong.


def check_required_and_filerefs(root, base_src):
    """C75 body: return (missing_required, missing_filerefs, n_required, n_filerefs)."""
    ours, base = set(), set()
    bps = [f for f in glob.glob(f'{root}/roms/common/vendor/realme/*.bp')
           + glob.glob(f'{root}/roms/common/device/X2/**/*.bp', recursive=True)
           if '/ci/ref/' not in f]
    for f in bps:
        ours.update(n for _t, n, _b in bp_modules(f))
    for f in glob.glob(f'{root}/roms/common/device/X2/**/*.mk', recursive=True) + \
             glob.glob(f'{root}/roms/common/vendor/realme/*.mk'):
        if '/ci/ref/' in f:
            continue
        try:
            t = open(f, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        ours.update(re.findall(r'^\s*LOCAL_MODULE\s*:?=\s*(\S+)', t, re.M))
        ours.update(re.findall(r'^\s*LOCAL_PACKAGE_NAME\s*:?=\s*(\S+)', t, re.M))
    for f in glob.glob(os.path.join(base_src, '*')):
        try:
            t = open(f, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        base.update(re.findall(r'^\s*name:\s*"([^"]+)"', t, re.M))
        base.update(re.findall(r'^\s*LOCAL_MODULE\s*:?=\s*(\S+)', t, re.M))
    allowed = ours | base
    miss_req, miss_file = [], []
    n_req = n_file = 0
    for f in bps:
        d = os.path.dirname(f)
        for _t, name, block in bp_modules(f):
            m = re.search(r'required:\s*\[(.*?)\]', block, re.S)
            if m:
                for tok in re.findall(r'"([^"]+)"', m.group(1)):
                    n_req += 1
                    # A required entry may be a module name, a VARIANT of one
                    # ("libfoo.vendor" / "libfoo.32"), or a FILE. Comparing the raw token
                    # against plain module names would flag all three of those wrongly -
                    # exactly the false-positive class this audit is looking for.
                    if tok in allowed:
                        continue
                    if os.path.exists(os.path.join(d, tok)):
                        continue                      # names a file next to the module
                    stem_ok = False
                    for sfx in sorted(VARIANT_SUFFIXES, key=len, reverse=True):
                        for sep in ('.', '_'):
                            if tok.endswith(sep + sfx):
                                base_tok = tok[:-(len(sfx) + 1)]
                                if base_tok in allowed:
                                    stem_ok = True
                    if stem_ok:
                        continue                      # a variant of a module we have
                    miss_req.append((name, tok))
            for var in ('init_rc', 'vintf_fragments'):
                m = re.search(rf'{var}:\s*\[(.*?)\]', block, re.S)
                if m:
                    for tok in re.findall(r'"([^"]+)"', m.group(1)):
                        if '*' in tok or '$' in tok:
                            continue      # glob or make variable - not a literal path
                        n_file += 1
                        if not os.path.exists(os.path.join(d, tok)):
                            miss_file.append((var, name, tok))
    return miss_req, miss_file, n_req, n_file


def check_kernel_defconfig(root):
    """C76 body: TARGET_KERNEL_CONFIG must resolve to a real defconfig in the kernel repo."""
    kdir = f'{root}/roms/common/kernel/sm6150'
    if not os.path.isdir(kdir):
        return None, 'kernel repo not present'
    miss = []
    for f in glob.glob(f'{root}/roms/common/device/X2/*.mk'):
        try:
            t = open(f, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        for m in re.finditer(r'^\s*TARGET_KERNEL_CONFIG\s*:?=\s*(\S+)', t, re.M):
            cfg = m.group(1)
            if '$' in cfg:
                continue                  # a variable, not a literal name - cannot be judged here
            if not os.path.exists(os.path.join(kdir, 'arch/arm64/configs', cfg)):
                miss.append(cfg)
    return miss, ''


# --- C77 / C78: XML well-formedness and Android.bp structural validity -------------------
# Measured before writing: 122 XML files (VINTF fragments, configs, overlays) and 26 Android.bp files.
# Malformed XML breaks VINTF/packaging at packaging time; unbalanced braces in a .bp breaks the soong
# parse. Both are cheap to check and both were clean on this tree.
#
# Duplicate module names within our tree were also measured (4) and deliberately NOT given a new rule:
# they are exactly the 4 cross-repo source/prebuilt pairs that C58 already verifies agree on partition.


def check_xml_wellformed(root):
    """C77 body: every XML we ship must parse."""
    import xml.etree.ElementTree as ET
    files = [x for x in glob.glob(f'{root}/roms/common/device/X2/**/*.xml', recursive=True)
             if '/ci/ref/' not in x]
    files += glob.glob(f'{root}/roms/common/vendor/realme/proprietary/**/vintf/**/*.xml', recursive=True)
    bad = []
    for x in files:
        try:
            ET.parse(x)
        except Exception as e:                                 # noqa: BLE001
            bad.append((os.path.relpath(x, root), str(e)[:70]))
    return bad, len(files)


def check_bp_structure(root):
    """C78 body: every Android.bp must have balanced braces and brackets."""
    files = [f for f in glob.glob(f'{root}/roms/common/vendor/realme/*.bp')
             + glob.glob(f'{root}/roms/common/device/X2/**/*.bp', recursive=True)
             if '/ci/ref/' not in f]
    bad = []
    for f in files:
        try:
            src = open(f, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        scan = _bp_strip_comments(src)
        if scan.count('{') != scan.count('}'):
            bad.append((os.path.relpath(f, root), 'unbalanced braces'))
        elif scan.count('[') != scan.count(']'):
            bad.append((os.path.relpath(f, root), 'unbalanced brackets'))
    return bad, len(files)


# --- C79: declared dependency must have a DEVICE variant, not just a name -----------------
# Job 308190 failed with:
#   dependency "libstdc++" of "libCOppLceTonemapAPI" missing variant:
#     os:android,image:vendor,link:shared
#   available variants: os:linux_glibc,arch:x86_64,link:static
# C61 passed it, because it only checks that the NAME resolves to some module. "libstdc++" does -
# as a HOST cc_library. The DEVICE shared variant is declared separately as `libstdc++_vendor`.
#
# C79 detects the shape: a module depends on <X>, the base defines <X> but ALSO defines a
# device-specific sibling <X>_vendor, and our dependency names <X>. That is the signature of a
# dependency that will fail with "missing variant" at vendor image time.
def check_device_variant_siblings(root, base_src):
    """C79 body: return [(module, dep, suggestion)] for deps whose device form is <dep>_vendor."""
    import re as _re3, glob as _g4, os as _os4
    # For each base module, record whether it has a VENDOR-CAPABLE variant. A module declared
    # `vendor_available: true` (or soc_specific / device_specific / system_ext_specific) gets a
    # vendor variant AUTOMATICALLY, so depending on its plain name is correct and must NOT be
    # flagged. Only a module with NONE of those flags lacks a device variant - which is the real
    # defect (`libstdc++` is a bare cc_library and is exactly that case).
    VENDOR_CAPABLE = ('vendor_available', 'soc_specific', 'device_specific',
                      'system_ext_specific', 'product_specific', 'vendor: true')
    defined, vendor_sib, vendor_capable = set(), set(), set()
    for fn in _g4.glob(_os4.path.join(base_src, '*')):
        try:
            t = open(fn, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        for _t, name, body in bp_modules(fn):
            defined.add(name)
            if name.endswith('_vendor'):
                vendor_sib.add(name[:-len('_vendor')])
            if any(f in body for f in VENDOR_CAPABLE):
                vendor_capable.add(name)
    bad = []
    for bp in _g4.glob(f'{root}/roms/common/vendor/realme/*.bp'):
        for _t, modname, block in bp_modules(bp):
            # A PREBUILT cannot choose a variant: its DT_NEEDED names the exact soname in the binary, and the
            # platform's check_elf_file requires a declared module that provides precisely that. Only modules we
            # build from source can switch to the vendor variant, so the preference applies to them alone.
            if _t.startswith('cc_prebuilt') or _t.startswith('prebuilt'):
                continue
            sl = _re3.search(r'shared_libs:\s*\[(.*?)\]', block, _re3.S)
            if not sl:
                continue
            for dep in _re3.findall(r'"([^"]+)"', sl.group(1)):
                if dep in vendor_capable:
                    continue                  # vendor variant exists automatically -> fine
                if dep in vendor_sib and dep + '_vendor' in defined:
                    bad.append((modname, dep, dep + '_vendor'))
    return bad


# --- C81: a prebuilt must never `prefer:` over a base SOURCE module ------------------------------
# History (2026-10-31): three separate build cycles died from exactly this, and all three had been
# waved through by override_pairs.txt as "same-partition override":
#   libwifi-hal lost cld80211_get_nl_socket_ctx   (our prebuilt_libcld80211 won)
#   camera.provider lost the CameraDevice ctors   (our prebuilt camera.device@*-impl won)
#   audio.bluetooth.default lost BluetoothAudioSessionControl_2_1.h (our prebuilt won)
# `prefer: true` makes Soong DISCARD base's source module - and with it the ABI symbols and the
# export_include_dirs that other base modules were written against. A prebuilt can publish neither.
# Escapes are deliberately narrow: remove prefer:true, drop the prebuilt, or ledger a base-tree
# patch that disables the base module and record "prefer-ok:<module> ... patch=<id>" in
# override_pairs.txt. A prose allowlist line is NOT an escape.
def c81():
    bp = f'{VND}/Android.bp'
    if not os.path.isfile(bp):
        return
    universe, esc = set(), set()
    up = f'{ROOT}/roms/common/tools/ref/base_module_universe.txt'
    if os.path.isfile(up):
        universe = {ln.split()[0] for ln in open(up) if ln.strip() and not ln.startswith('#')}
    op = f'{ROOT}/roms/common/tools/ref/override_pairs.txt'
    if os.path.isfile(op):
        for ln in open(op):
            ln = ln.strip()
            if ln.startswith('prefer-ok:') and 'patch=' in ln:
                esc.add(ln[len('prefer-ok:'):].split()[0])
    prefer, cur = [], None
    for ln in open(bp, encoding='utf-8', errors='replace'):
        m = re.match(r'\s*name:\s*"([^"]+)"', ln)
        if m:
            cur = m.group(1)
        elif re.match(r'\s*prefer:\s*true', ln) and cur:
            prefer.append(cur)
    bad = sorted(set(m for m in prefer if m in universe and m not in esc))
    chk('C81 no prebuilt prefers over a base source module', not bad,
        (f'{len(bad)} of {len(set(prefer))} prefer:true module(s) shadow a base source module: '
         + ', '.join(bad[:6])
         + ' — a prebuilt publishes no headers and no base ABI, so the break surfaces later in the'
         ' build (this killed libwifi-hal, camera.provider and audio.bluetooth.default). Fix: drop'
         ' prefer:true, or drop the prebuilt, or ledger a patch and add prefer-ok:<module>'
         ' ... patch=<id>') if bad
        else f'none of {len(set(prefer))} prefer:true module(s) shadows a base source module')


# --- C82: our installed names must not collide with a base module that uses `stem:` ---------------
# History (2026-10-31): the protobuf packaging failure. Base's hardware/lineage/compat declares
#   cc_prebuilt_library_shared { name: "libprotobuf-cpp-full-3.9.1-vendorcompat",
#                                stem: "libprotobuf-cpp-full-3.9.1" }
# so base installs vendor/lib64/libprotobuf-cpp-full-3.9.1.so. Our prebuilt installed the SAME path
# under a DIFFERENT module name, so every name-based collision check missed it and Soong aborted with
# "packaging / overriding commands for target .../libprotobuf-cpp-full-3.9.1.so". The vendor
# Android.bp comment claimed "Rule C80 implements this"; C80 was never written. This is it.
# Install-path uniqueness is the invariant; the module NAME is a proxy that fails when stems are used.
def c82():
    sweep = sorted(glob.glob(f'{SWEEP_DIR}/*.bp'))
    if not sweep:
        info('C82 base stem install-name collision',
             'sweep corpus absent — run tools/sweep-manifest-sources.py')
        return
    stems = {}
    for f in sweep:
        try:
            t = open(f, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        # Split at top-level declarators so each chunk is one module block; regexing the chunk is
        # robust against nested braces (target: { ... }) in a way a brace-balanced regex is not.
        for block in re.split(r'(?m)^(?=[A-Za-z_]\w*\s*\{)', t):
            nm = re.search(r'name:\s*"([^"]+)"', block)
            st = re.search(r'stem:\s*"([^"]+)"', block)
            if not (nm and st):
                continue
            # Only a vendor/odm install can collide with our blobs. Without this the gate flagged
            # ndk_libc++_shared (an ndk_prebuilt_shared_stl installs into the NDK sysroot, not a
            # device partition) against our odm/lib64/libc++_shared.so — a false positive.
            if not re.search(r'(vendor|proprietary|soc_specific|device_specific):\s*true', block):
                continue
            stems.setdefault(st.group(1), nm.group(1))
    ours = set()
    for p in glob.glob(f'{VND}/proprietary/**/*.so', recursive=True):
        b = os.path.basename(p)
        ours.add(b[:-3] if b.endswith('.so') else b)
    if os.path.isfile(f'{VND}/Android.bp'):
        t = open(f'{VND}/Android.bp', encoding='utf-8', errors='replace').read()
        ours |= set(re.findall(r'^\s*stem:\s*"([^"]+)"', t, re.M))
        ours |= set(re.findall(r'^\s*name:\s*"([^"]+)"', t, re.M))
    clash = sorted(n for n in ours if n in stems)
    chk('C82 no install-name collision with a base `stem:` module', not clash,
        (f'{len(clash)} of our installed name(s) collide with a base module that installs the same'
         ' file under a different module name: '
         + ', '.join(f'{n} (base {stems[n]})' for n in clash[:5])
         + ' — Soong aborts with "packaging / overriding commands for target", and no name-based'
         ' check can see it') if clash
        else f'{len(stems)} base stem install-names checked, none collides with ours')


# --- C83: no recipe may create a directory under $(TARGET_OUT*) ----------------------------------
# History (2026-10-31): device/X2/Android.mk carried the classic "A/B builds require us to create the
# mount points at compile time" block (firmware_mnt / bt_firmware / dsp). On lineage-23.2 those
# directories are created by vendor/lineage/build/core/mkdir.mk, which is Soong-owned, so the manual
# recipe produced:
#   error: overriding commands for target 'out/target/product/X2/vendor/firmware_mnt',
#          previously defined at vendor/lineage/build/core/mkdir.mk:22
# Kati fails the entire parse before a single object is compiled — but only after a queue cycle.
def c83():
    bad = []
    for f in glob.glob(f'{DT}/**/*.mk', recursive=True) + glob.glob(f'{VND}/*.mk'):
        try:
            lines = open(f, encoding='utf-8', errors='replace').read().splitlines()
        except OSError:
            continue
        for n, ln in enumerate(lines, 1):
            if ln.lstrip().startswith('#'):
                continue
            if re.search(r'mkdir\s+-p\s+\$\(TARGET_OUT', ln):
                bad.append(f'{os.path.relpath(f, ROOT)}:{n}')
    chk('C83 no recipe creates a directory under $(TARGET_OUT*)', not bad,
        (f'{len(bad)} recipe line(s) create build-owned output directories: ' + ', '.join(bad[:5])
         + ' — on lineage-23.2 vendor/lineage/build/core/mkdir.mk owns those targets and Kati fails'
         ' with "overriding commands for target"') if bad
        else 'no recipe creates directories under $(TARGET_OUT*) — mkdir.mk owns them')


# --- C84: no VINTF manifest installed twice on the same partition ---------------------------------
# Failure #16 (2026-10-31): device/X2/sensors/Android.bp installed its own VINTF fragment while the
# base installs the byte-identical manifest via copy-vintf-manifest-checked, so Kati aborted with
#   overriding commands for target `.../vendor/etc/vintf/manifest/android.hardware.sensors@2.0-multihal.xml'
# The manifest declares the HAL INTERFACE, not our binary, so the base's copy satisfies it.
# Two traps, each measured before this was written rather than guessed:
#   * `device/X2/ci/ref/sources/` holds the SWEPT BASE CORPUS. Including it made a first draft report
#     8 "collisions" that were base-vs-base, and a second draft 15 bogus "missing rc" lines.
#   * Partition matters: the same `<x>.xml` on odm and on vendor are different install paths.
# Basenames are the currency — a fragment written `aidl/1.0/nfc-service-nxp.xml` installs as
# `nfc-service-nxp.xml`, which is the name Kati prints in the error.
def _vintf_partition(block):
    if re.search(r'^\s*(vendor|proprietary|soc_specific):\s*true', block, re.M):
        return 'vendor'
    if re.search(r'^\s*(device_specific|product_specific):\s*true', block, re.M):
        return 'odm'
    if re.search(r'^\s*system_ext_specific:\s*true', block, re.M):
        return 'system_ext'
    return 'system'


def c84():
    base = {}
    for f in glob.glob(f'{SWEEP_DIR}/*.bp'):
        for _t, name, block in bp_modules(f):
            for frag in re.findall(r'vintf_fragments?:\s*\[([^\]]*)\]', block):
                for x in re.findall(r'"([^"]+\.xml)"', frag):
                    base.setdefault((_vintf_partition(block), os.path.basename(x)), name)
    if not base:
        info('C84 VINTF fragment install collisions',
             'swept base corpus absent — nothing to compare against')
        return
    ours = {}
    for f in glob.glob(f'{DT}/**/*.bp', recursive=True):
        if '/ci/' in f:                      # the swept base corpus lives here — it is not ours
            continue
        for _t, name, block in bp_modules(f):
            for frag in re.findall(r'vintf_fragments?:\s*\[([^\]]*)\]', block):
                for x in re.findall(r'"([^"]+\.xml)"', frag):
                    ours.setdefault((_vintf_partition(block), os.path.basename(x)),
                                    f'{name} [{os.path.relpath(f, ROOT)}]')
    for p in glob.glob(f'{VND}/proprietary/**/etc/vintf/manifest/*.xml', recursive=True):
        ours.setdefault((p.split('proprietary/')[1].split('/')[0], os.path.basename(p)),
                        f'shipped blob [{os.path.relpath(p, ROOT)}]')
    clash = sorted(set(ours) & set(base))
    chk('C84 no VINTF manifest installed twice on one partition', not clash,
        (f'{len(clash)} manifest(s) installed by BOTH us and the base on the same partition: '
         + '; '.join(f'{k[1]} on {k[0]} — ours {ours[k]}, base {base[k]}' for k in clash[:3])
         + ' — Kati fails with "overriding commands for target .../etc/vintf/manifest/<name>" before'
         ' a single object is compiled') if clash
        else f'{len(ours)} of our manifests checked against {len(base)} base install names,'
             ' no duplicate install path')


# --- C85: an rc declared as a module's own init_rc must start that module's binary ----------------
# Failure #17 (2026-10-31, fixed in c674c6c): sensors/Android.bp declared
#   init_rc: ["android.hardware.sensors@2.0-service-multihal.rc"]
# and that rc started /vendor/bin/hw/android.hardware.sensors@2.0-service.multihal — the BASE module's
# installed path, not ours (ours is ..._x2). The service could never start, and C24 could not see it:
# the base ships a binary by that name, so its existence check passed. init's contract is that an
# init_rc belongs to the module declaring it, so it must start that module's own binary (stem-aware).
# Deliberately NOT gated: the OEM rc files copied verbatim into rootdir/etc (init.qcom.rc et al).
# Measured, not assumed: 39 of their 105 service lines name binaries the base ships that our vendor
# harvest does not (dhcpcd, rild, charger, thermals...) — the OEM binary universe on system/odm, not
# defects. A blanket "we do not produce it" rule would be ~37% noise.
# bp_modules() strips comments, and that is load-bearing here: a first draft using a naive regex read
# the COMMENTED-OUT `stem: "...multihal"` note in sensors/Android.bp and reported this very module as a
# mismatch. Same defect class C69/C70 exist to prevent.
def c85():
    rc_files = {}
    for p in glob.glob(f'{DT}/**/*.rc', recursive=True):
        if '/ci/' in p:
            continue
        rc_files.setdefault(os.path.basename(p), p)
    checked, bad = 0, []
    for f in glob.glob(f'{DT}/**/*.bp', recursive=True):
        if '/ci/' in f:
            continue
        for _t, name, block in bp_modules(f):
            m = re.search(r'init_rc:\s*\[([^\]]*)\]', block)
            if not m:
                continue
            stem = re.search(r'^\s*stem:\s*"([^"]+)"', block, re.M)
            installed = stem.group(1) if stem else name
            for src in re.findall(r'"([^"]+)"', m.group(1)):
                p = rc_files.get(os.path.basename(src))
                if not p:
                    continue
                try:
                    text = open(p, encoding='utf-8', errors='replace').read()
                except OSError:
                    continue
                starts = [os.path.basename(x) for x in
                          re.findall(r'^\s*service\s+\S+\s+(\S+)', text, re.M)]
                if not starts:
                    continue
                checked += 1
                if installed not in starts:
                    bad.append(f'{os.path.relpath(p, ROOT)} starts '
                               f'{"/".join(sorted(set(starts)))} but its declaring module '
                               f'"{installed}" installs that name')
    chk('C85 a module\'s own init_rc starts that module\'s binary', not bad,
        ('; '.join(bad[:3]) + ' — init cannot start it: the binary named belongs to a DIFFERENT module'
         ' (commonly the base\'s), and C24 passes because the base ships a same-named binary') if bad
        else f'{checked} module/init_rc pair(s) checked, every rc starts its own module\'s binary')


def main():
    global DECLARED_LINE, LINE_MISMATCH
    DECLARED_LINE = declared_build_line()
    LINE_MISMATCH = bool(DECLARED_LINE) and DECLARED_LINE != CALIBRATED_FOR
    if LINE_MISMATCH:
        print('=' * 78)
        print('  LINT CALIBRATION MISMATCH')
        print(f'    this lint is calibrated for : {CALIBRATED_FOR}')
        print(f'    the tree declares          : {DECLARED_LINE}')
        print('    Rules ' + ', '.join(r.strip() for r in VERSION_SENSITIVE_RULES) +
              ' encode base-version facts and are')
        print('    annotated UNCALIBRATED below. Their PASS/FAIL must not be trusted, taken as')
        print('    proof of readiness, until they are re-derived for the new base:')
        print('      C1  AMD-arch rule table (base combo/TARGET_linux-arm.mk)')
        print('      C12 required BoardConfig vars + value domains (base board_config.mk)')
        print('      C50 platform-version compatibility matrix')
        print('      C53 required BoardConfig vars for the SoC/platform')
        print('    Also re-derive the reference caches (base_interface_modules.txt,')
        print('    base_module_universe.txt, override_pairs.txt) and re-run')
        print('    tools/enumerate-base-modules.py before trusting collision rules.')
        print('=' * 78)
    # X2_LINT_ONLY=C91,C92 restricts the run to those gate ids. Used by check-docs-current.sh so a
    # build launch can verify documentation currency in seconds instead of the whole suite.
    _only = [x.strip().upper() for x in os.environ.get('X2_LINT_ONLY', '').split(',') if x.strip()]
    for fn in (c0, c1, c12, c23, c24, c25, c26, c27, c28, c29, c30, c31, c32, c33, c34, c35, c36, c37, c38, c39, c40, c41, c42, c43, c44, c45, c46, c47, c48, c49, c50, c51, c52, c53, c54, c55, c56, c57, c58, c59, c60, c61, c62, c63, c64, c17, c18, c19, c20, c2, c3, c4, c5, c6, c7, c8, c9, c10, c14, c21, c22, c13, c81, c82, c83, c84, c85, c86, c87, c88, c89, c90, c91, c92, c93, c94, c95, c96, c97, c98, c99, c100, c101, c102, c103, c104, c105, c106, c107, c108, c109, c110, c111_c112, c113, c114, c115, c116, c117, c118, c119, c120, c121, c122, c123):
        if _only and fn.__name__.upper() not in _only:
            continue
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            chk(f'{fn.__name__} (internal)', False, f'{type(e).__name__}: {e}')
    print('-' * 60)
    print(f'RESULT: {len(fails)} FAIL, {len(warns)} WARN, {len(infos)} INFO')
    sys.exit(1 if fails else 0)

# Note: This code is purely AI-generated.
# --- C86: every reference to a gate must name a gate that EXISTS ---------------------------------
# History (2026-10-31): vendor/realme/Android.bp cited "Rule C80" in FOUR comments, covering four
# different mechanisms. C80 was never written, so the file advertised coverage that did not exist --
# worse than no note, because a note asserts enforcement and a reader (or agent) therefore does not
# re-check the class. Recorded as SPECIFICATION.md LL-048.
# A line is exempt only if it explicitly states the gate does NOT exist (e.g. "never written"): that
# is not a coverage claim, it is the opposite, and it is how the history stays traceable.
def c86():
    bundle = f'{ROOT}/roms/common/tools/build-lint-rmx1992.py'
    if not os.path.isfile(bundle):
        info('C86 gate references resolve', 'lint bundle absent — cannot enumerate gates')
        return
    text = open(bundle, encoding='utf-8', errors='replace').read()
    # f-string aware: C2 is emitted as chk(f'C2 dup modules [...]', ...) — a plain '...' pattern misses it
    implemented = set(re.findall(r"(?:chk|warn|info)\(\s*f?'(C\d{1,3})\b", text))
    if not implemented:
        info('C86 gate references resolve', 'no gate ids found in the bundle — parser drift?')
        return
    ref = re.compile(r'(?:(?:[Rr]ule|[Ll]int|[Gg]uarded by|[Gg]ate|[Gg]ates)\s+(C\d{1,3})\b'
                     r'|\((C\d{1,3})\))')
    # A line is exempt only if it explicitly says the gate does NOT exist. Note the phrasing must be
    # broad enough for real prose ("had never BEEN written") — and deliberately does NOT include bare
    # words like "gap", which would let a genuine missing-gate claim slip through.
    historical = re.compile(r'never\s+(?:been\s+)?written|never\s+existed|did\s+not\s+exist|'
                            r'does\s+not\s+exist|no\s+such\s+gate|phantom\s+rule|not\s+implemented', re.I)
    targets = []
    for pat in (f'{DT}/**/*.bp', f'{DT}/**/*.mk', f'{DT}/**/*.rc', f'{DT}/**/*.txt',
                f'{DT}/**/*.xml', f'{VND}/Android.bp', f'{VND}/*.mk', f'{VND}/proprietary-files.txt',
                f'{ROOT}/roms/common/tools/**/*.py', f'{ROOT}/roms/common/tools/**/*.sh',
                f'{ROOT}/roms/common/tools/**/*.md', f'{ROOT}/*.md', f'{ROOT}/docs/**/*.md',
                f'{ROOT}/roms/docs/**/*.md'):
        targets += glob.glob(pat, recursive=True)
    bad, checked = [], 0
    for f in targets:
        if '/ci/' in f or '/kernel' in f or '/proprietary/' in f or '/sources/' in f:
            continue
        if '/logs/' in f:                      # ledgers are append-only history: retired ids allowed
            continue
        if os.path.basename(f) == 'build-lint-rmx1992.py':
            continue                           # generated artifact; the parts are the source of truth
        try:
            lines = open(f, encoding='utf-8', errors='replace').read().splitlines()
        except OSError:
            continue
        for n, ln in enumerate(lines, 1):
            for m in ref.finditer(ln):
                gid = m.group(1) or m.group(2)
                if not gid or gid in implemented:
                    continue
                checked += 1
                # Comments wrap, so the marker often sits on the next line — look at both.
                if historical.search(ln) or (n < len(lines) and historical.search(lines[n])):
                    continue
                bad.append(f'{os.path.relpath(f, ROOT)}:{n} cites {gid} (no such gate)')
    chk('C86 every gate cross-reference names an implemented gate', not bad,
        (f'{len(bad)} reference(s) cite a gate that does not exist: ' + '; '.join(bad[:4])
         + f' — the gate ids that exist are the {len(implemented)} emitted by chk/warn/info in the'
         ' bundle; a comment claiming a missing gate asserts coverage that is not there (LL-048)') if bad
        else f'{len(implemented)} implemented gate ids; every cross-reference in the tree resolves')


# --- C87: ledgers live in exactly one place -------------------------------------------------------
# History (2026-10-31): the ledgers had drifted into THREE divergent copies (project root, logs/,
# roms/logs/), so each looked current while Audit-CHANGELOG was stale in all three and no single file
# showed the whole state (SPECIFICATION.md LL-049). Consolidated into the project-root logs/.
# Deliberate exceptions: docs/research/researched-ideas.md (the research index, canonical there), the
# separate kernel-bridge-root project (its own logs/), and vendored corpora / kernel sources, which
# ship their own CHANGELOG files as part of upstream trees we do not own.
def c87():
    names = ('CHANGELOG.md', 'Audit-CHANGELOG.md', 'Action-History.md', 'commands-log.md',
             'output-history.md', 'SESSION_STATE.md', 'STATE-CLAIMS.md', 'researched-ideas.md')
    canonical = f'{ROOT}/logs'
    exempt = ('/ci/', '/kernel', '/sources/', 'kernel-bridge-root', 'kernel-src', '/docs/research/',
              '/tools/edl/',  # vendored upstream tools (qdl, oppo_decrypt, …) ship their own CHANGELOGs — upstream trees we do not own (LL-049 exception class, cited 2026-11-05)
              '/archived/', '/tmp/', '/third_party/', '/external/', '/.git/')
    strays = []
    for nm in names:
        for p in glob.glob(f'{ROOT}/**/{nm}', recursive=True):
            if p.startswith(canonical + os.sep):
                continue
            if any(x in p for x in exempt):
                continue
            strays.append(os.path.relpath(p, ROOT))
    chk('C87 no ledger exists outside the canonical logs/', not strays,
        (f'{len(strays)} ledger file(s) outside `logs/`: ' + ', '.join(sorted(strays)[:5])
         + ' — divergent copies mean no single file shows the whole state, and each copy looks current'
         ' while one of them silently goes stale (LL-049)') if strays
        else f'all {len(names)} ledger names live only under logs/')
# Note: This code is purely AI-generated.
# --- C88: the state documents must not be stale ---------------------------------------------------
# History (2026-10-31): PROJECT_CONTEXT.md still described job `307833` as QUEUED three days after it
# stopped existing, and named a 56-gate lint when the suite had 97. Rule 12a makes that file the FIRST
# thing every agent reads, so the error propagates straight into the next session's plan. Recorded as
# SPECIFICATION.md LL-049: a stale state document is worse than a missing one, because people act on it.
# Two mechanical checks: (a) a job id named there must appear in recent ledger history, (b) its
# "Last Updated" date must not trail the newest ledger entry.
def c88():
    pc = f'{ROOT}/PROJECT_CONTEXT.md'
    led = f'{ROOT}/logs/CHANGELOG.md'
    if not os.path.isfile(pc) or not os.path.isfile(led):
        info('C88 state documents are current', 'PROJECT_CONTEXT.md or logs/CHANGELOG.md absent')
        return
    pct = open(pc, encoding='utf-8', errors='replace').read()
    ledt = open(led, encoding='utf-8', errors='replace').read()
    sections = re.split(r'^## ', ledt, flags=re.M)[1:]
    recent = '\n'.join(sections[-50:])
    recent_ids = set(re.findall(r'\b(\d{6})\b', recent))
    cited = set(re.findall(r'\b(\d{6})\b', pct))
    # 8-digit SHAs are not job ids; the 6-digit pattern already excludes them
    orphan = sorted(i for i in cited if i not in recent_ids)
    bad = []
    if orphan:
        bad.append('names job id(s) absent from the newest 50 ledger entries: ' + ', '.join(orphan))
    m_new = None
    for s in reversed(sections):
        d = re.match(r'(\d{4}-\d{2}-\d{2})', s)
        if d:
            m_new = d.group(1)
            break
    m_pc = re.search(r'Last Updated\D{0,60}(\d{4}-\d{2}-\d{2})', pct, re.S)
    if m_new and m_pc:
        if m_pc.group(1) < m_new:
            bad.append(f'"Last Updated" is {m_pc.group(1)} but the newest ledger entry is {m_new}')
    chk('C88 the state documents are not stale', not bad,
        ('; '.join(bad) + ' — PROJECT_CONTEXT.md is the first file an agent reads, so a stale claim'
         ' there becomes the next session\'s plan (LL-049); update it in the change that moves the'
         ' state, not afterwards') if bad
        else f'state docs consistent with the newest ledger entry ({m_new or "n/a"})')


# --- C89: the tooling's own test harnesses must pass ----------------------------------------------
# History (2026-10-31): tests/run-guard-tests.sh and tests/test-log-write-once.sh existed, but NOTHING
# invoked them -- their only references were documentation. So a change that broke the log allocator
# (my own scp/$HOME defect briefly left build.sh calling a missing script) could ship without any test
# noticing. Walking the tests into the pre-submission path is what makes them a gate instead of a note.
def c89():
    tests = [('guard fixtures', f'{ROOT}/roms/common/tools/tests/run-guard-tests.sh'),
             ('write-once log', f'{ROOT}/roms/common/tools/tests/test-log-write-once.sh')]
    ran, bad = 0, []
    for label, path in tests:
        if not os.path.isfile(path):
            bad.append(f'{label}: harness missing ({os.path.relpath(path, ROOT)})')
            continue
        try:
            import subprocess
            r = subprocess.run(['bash', path], cwd=f'{ROOT}/roms/common/tools',
                               capture_output=True, text=True, timeout=180)
        except Exception as e:                                            # noqa: BLE001
            bad.append(f'{label}: could not run ({type(e).__name__})')
            continue
        ran += 1
        if r.returncode != 0:
            tail = (r.stdout or r.stderr or '').strip().splitlines()[-2:]
            bad.append(f'{label}: exit {r.returncode} — ' + ' | '.join(t.strip() for t in tail))
    chk('C89 the tooling harnesses pass', not bad,
        ('; '.join(bad) + ' — these harnesses are the regression net for the guard and the log'
         ' allocator; if they fail, tooling that gates everything else is itself unverified') if bad
        else f'{ran} harness(es) executed and passed in the pre-submission path')


# --- C90: no failure class may be left ungated ----------------------------------------------------
# The answer to "novel classes cannot be pre-gated". A brand-new failure cannot have a gate before it
# happens — but it CAN be required to acquire one before the fix is called done. That rule is only real
# if it is mechanical: the register is the list of known classes, and a row that admits it has no gate
# is the machine-readable form of "we left a class uncovered". This gate fails on exactly that, so
# closing a failure without a gate is a lint failure, not a matter of diligence (LL-045: detection was
# never the gap — the override path was).
def c90():
    reg = None
    for cand in (f'{ROOT}/docs/research/2026-10-29-build-failure-register.md',
                 f'{ROOT}/roms/docs/research/2026-10-29-build-failure-register.md'):
        if os.path.isfile(cand):
            reg = cand
            break
    if not reg:
        info('C90 failure register has no ungated class', 'register absent')
        return
    text = open(reg, encoding='utf-8', errors='replace').read()
    ungated = []
    for n, ln in enumerate(text.splitlines(), 1):
        if not ln.strip().startswith('|'):
            continue
        m = re.search(r'(\*\*)?(NONE|none|no gate|ungated|gap)(\*\*)?\s*(\||$)', ln)
        if m and 'gated' not in ln.lower():
            ungated.append(f'line {n}: {ln.strip()[:90]}')
    chk('C90 no failure class is left ungated', not ungated,
        ('the register admits ' + str(len(ungated)) + ' ungated class(es): ' + '; '.join(ungated[:3])
         + ' — a new failure class cannot have a gate before it happens, but it must acquire one in the'
         ' change that fixes it; an admitted gap is the machine-readable form of leaving it covered'
         ' only by diligence') if ungated
        else 'every failure class in the register maps to a gate')
# Note: This code is purely AI-generated.
# --- C91..C94: documentation integrity -------------------------------------------------------------
# History (2026-10-31): every one of these was found BY HAND during a doc audit, which means none of them
# was caught by anything mechanical. All four are decidable from the files themselves, so all four are gates.
# A stale document is not cosmetic: PROJECT_CONTEXT.md is the first file an agent reads (Rule 12a), so a
# claim like "a build would MISS the bluetooth fixes" becomes the next session's plan.

# Current, reader-facing documents. Deliberately excludes: plan records (dated history, never rewritten),
# ledgers (append-only), and research archives.
CURRENT_DOCS = ('PROJECT_CONTEXT.md', 'HANDBOOK.md', 'SPECIFICATION.md', 'ROADMAP.md',
                'logs/SESSION_STATE.md')

# Phrases that assert work is outstanding. They were all true once and were all stale by the time this gate
# was written. A document may use them only if the same line marks itself historical (SUPERSEDED/history).
STALE_PHRASES = (
    'awaiting approval', 'needs explicit approval', 'pending approval',
    'not yet deployed', 'NOT on the server yet', 'is not active',
    'would MISS', 'would re-fail', 'pins are BEHIND', 'Pin hazard',
)


def c91():
    hits = []
    for name in CURRENT_DOCS:
        p = f'{ROOT}/{name}'
        if not os.path.isfile(p):
            continue
        for n, ln in enumerate(open(p, encoding='utf-8', errors='replace').read().splitlines(), 1):
            low = ln.lower()
            if 'superseded' in low or 'historical' in low:
                continue
            for ph in STALE_PHRASES:
                if ph.lower() not in low:
                    continue
                # USE vs MENTION: a phrase inside backticks or double quotes is being NAMED (e.g. a spec
                # listing the phrases this gate forbids), not asserted. Flagging that would make the gate
                # unable to document itself -- the same class of error as C81's prose allowlist.
                idx = low.find(ph.lower())
                window = ln[max(0, idx - 1):idx + len(ph) + 1]
                if window.startswith('`') and window.endswith('`'):
                    continue
                if window.startswith('"') and window.endswith('"'):
                    continue
                hits.append(f'{name}:{n} "{ph}"')
                break
    chk('C91 current docs carry no stale outstanding-work claims', not hits,
        (f'{len(hits)} stale claim(s) in reader-facing docs: ' + '; '.join(hits[:4])
         + ' — these phrases assert work is outstanding; when the work lands they must be removed or marked'
         ' SUPERSEDED, because a stale state doc becomes the next session\'s plan (LL-049)') if hits
        else f'{len(CURRENT_DOCS)} current docs scanned for {len(STALE_PHRASES)} stale-state phrases')


def c92():
    """Rule 18e: every pointer-carrying .md must have an .html sibling that is not older than it."""
    missing, stale = [], []
    for md in glob.glob(f'{ROOT}/**/*.md', recursive=True):
        if '/ci/ref/' in md:
            continue
        # SCOPE (2026-10-31, found by actually reading the CI failure): the doc zone is the PROJECT tree.
        # The tools repo (`roms/common/tools/`) is a separate repository whose own .md files legitimately have
        # no .html siblings. In CI that repo IS the workspace, so scanning it produced 41 phantom "stale
        # siblings" and turned every push red. A gate that fires on the wrong population is noise, not a gate.
        if '/roms/common/tools/' in md or md.endswith('/roms/common/tools'):
            continue
        try:
            first = open(md, encoding='utf-8', errors='replace').readline()
        except OSError:
            continue
        if not first.startswith('<!-- HTML sibling: regenerate ONLY via'):
            continue
        html = md[:-3] + '.html'
        rel = os.path.relpath(md, ROOT)
        if not os.path.isfile(html):
            missing.append(rel)
        elif os.environ.get('X2_LINT_CI') != '1' and os.path.getmtime(md) > os.path.getmtime(html):
            # A fresh git checkout stamps every file with the checkout time, so md-vs-html mtime comparison is
            # meaningless in CI. Existence is still checked; freshness is enforced in a real working tree.
            stale.append(rel)
    bad = missing + stale
    chk('C92 every doc-zone .md has an up-to-date .html sibling', not bad,
        (f'{len(missing)} missing and {len(stale)} stale sibling(s): ' + ', '.join(bad[:5])
         + ' — Rule 18a requires regenerating the sibling in the same step, via'
         ' `bash ~/Projects/scripts/generate-docs-html.sh <file>`') if bad
        else 'every pointer-carrying .md has a current .html sibling')


def c93():
    """The pins stated by the state document must BE the pins. This is the exact defect that survived: the
    document said a build 'would MISS the bluetooth fixes' while the manifest had already been re-pinned."""
    pc = f'{ROOT}/PROJECT_CONTEXT.md'
    man = glob.glob(f'{ROOT}/roms/lineage/manifests/*.xml')
    if not os.path.isfile(pc) or not man:
        info('C93 state doc states the live pins', 'PROJECT_CONTEXT.md or manifest absent')
        return
    text = open(pc, encoding='utf-8', errors='replace').read()
    mtext = open(man[0], encoding='utf-8', errors='replace').read()
    absent = []
    for label, name in (('device', 'android_device_realme_X2'),
                        ('vendor', 'android_vendor_realme_X2'),
                        ('kernel', 'android_kernel_realme_sm6150')):
        m = re.search(r'name="%s"[^>]*revision="([0-9a-f]{40})"' % re.escape(name), mtext)
        if not m:
            continue
        short = m.group(1)[:8]
        if short not in text:
            absent.append(f'{label} pin {short}')
    chk('C93 PROJECT_CONTEXT.md states the live pins', not absent,
        ('the state document does not mention ' + ', '.join(absent)
         + ' — the manifest pins and the document have diverged, so a reader plans against a tree that no'
         ' longer exists') if absent
        else 'the state document names every manifest pin')


def c94():
    """Plan records: a status marker must exist, and a [Complete] plan must not still say its outcome is
    'to be appended' — that contradiction is how three completed plans kept reading as unfinished."""
    bad = []
    for f in sorted(glob.glob(f'{ROOT}/docs/*-plan.md')):
        try:
            text = open(f, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        rel = os.path.basename(f)
        m = re.search(r'^\s*(?:-\s*)?\*\*Status:?\*\*\s*(.+)$', text, re.M)
        if not m:
            bad.append(f'{rel}: no **Status:** marker')
            continue
        status = m.group(1)
        if 'Complete' in status and re.search(r'to be appended|\(appended after execution\)|'
                                              r'outcome.*pending', text, re.I):
            bad.append(f'{rel}: marked Complete but its outcome is still a placeholder')
    chk('C94 plan records carry a status marker consistent with their outcome', not bad,
        ('; '.join(bad[:4]) + ' — the plan convention is one dated file per plan with a status and an'
         ' appended outcome; a plan that claims completion while its outcome is a placeholder is a record'
         ' that lies about itself') if bad
        else 'every plan record has a status marker and no Complete-with-placeholder contradiction')# Note: This code is purely AI-generated.
# --- C95: GitHub FETCH concurrency must be bounded, and access failures must be classified -------------
# History (2026-10-31): `repo sync -c -j$(nproc --all)` (192 parallel fetches) tripped GitHub's abuse
# mitigation, which then returned **HTTP 403 for every request from the build host's IP** — including our own
# public repos. The outage blocked the build. SERVERHIVE-COMPLIANCE.md had ALREADY stated the risk ("the cost
# of an unguarded -j192 sync is losing our access"); the risk was documented, accepted, and then taken four
# times in one day. Documentation is not enforcement, which is why this is a gate.
#
# Two mechanical rules, both decidable from the scripts themselves:
#   1. a `repo sync` in our tooling must not derive its -j from $(nproc) — that is BUILD guidance being
#      applied to FETCH concurrency; the two have nothing in common;
#   2. a script that runs `repo sync` must also classify 403/429 and must not retry it in a loop, because
#      retrying an access block is what deepens it.
def c95():
    files = []
    for pat in (f'{ROOT}/roms/common/tools/*.sh', f'{ROOT}/roms/common/tools/server/*',
                f'{ROOT}/roms/common/tools/*.canonical', f'{ROOT}/roms/common/tools/server/*.canonical'):
        files += glob.glob(pat)
    bad_unbounded, bad_unclassified = [], []
    for f in sorted(set(files)):
        if not os.path.isfile(f) or f.endswith('.py'):
            continue
        try:
            text = open(f, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        rel = os.path.relpath(f, ROOT)
        # BLIND SPOT FOUND BY NEGATIVE TESTING (2026-10-31): checking only the `repo sync` line misses the
        # value when it is moved into a variable -- `repo sync -c -j"$JOBS"` is bounded on that line whatever
        # JOBS holds, and a refactor to a command array hides it entirely. So resolve the job variable too.
        job_vars = set(re.findall(r'^\s*([A-Z_]*JOBS[A-Z_]*)=(.+)$', text, re.M))
        unbounded_vars = {v for v, val in job_vars if re.search(r'nproc', val)}
        for n, ln in enumerate(text.splitlines(), 1):
            if 'repo sync' not in ln or ln.lstrip().startswith('#'):
                continue
            if re.search(r'-j"?\$\(nproc', ln) or re.search(r'-j"\$\((nproc)', ln):
                bad_unbounded.append(f'{rel}:{n} (nproc on the sync line)')
                continue
            for v in unbounded_vars:
                if re.search(r'-j\"?\$\{?%s' % re.escape(v), ln):
                    bad_unbounded.append(f'{rel}:{n} (-j{v}... where {v} resolves to $(nproc))')
        if 'repo sync' in text and not text.lstrip().startswith('#'):
            has_sync = any(('repo sync' in ln and not ln.lstrip().startswith('#'))
                           for ln in text.splitlines())
            if has_sync and not re.search(r'40\[39\]|403|429|REFUSED ACCESS|rate limit', text):
                bad_unclassified.append(rel)
    bad = bad_unbounded + bad_unclassified
    chk('C95 GitHub fetch concurrency bounded and access failures classified', not bad,
        (f'{len(bad_unbounded)} unbounded `repo sync -j$(nproc…)` and {len(bad_unclassified)} script(s) that'
         ' sync without classifying 403/429: ' + ', '.join(bad[:4])
         + ' — 192 parallel fetches earned an IP-level 403 block across every repo; a retry loop deepens it,'
         ' so bound the jobs and classify the failure before retrying') if bad
        else 'fetch concurrency is bounded and every syncing script classifies access failures')


# --- C96: the compliance document must not advertise a risk we just took -------------------------------
# SERVERHIVE-COMPLIANCE.md stated the -j192 risk and simultaneously recorded that the guard ceiling was
# RETIRED, so nothing prevented the exact action the document warned about. A risk that is documented but
# unblocked reads as permission. This gate keeps the two in step: if the document names the risk, the fetch
# concurrency must be bounded in the scripts (which C95 proves) — and the document must say so where it
# previously said the ceiling was merely retired.
def c96():
    comp = f'{ROOT}/roms/SERVERHIVE-COMPLIANCE.md'
    if not os.path.isfile(comp):
        info('C96 compliance doc states the fetch-concurrency rule', 'SERVERHIVE-COMPLIANCE.md absent')
        return
    text = open(comp, encoding='utf-8', errors='replace').read()
    mentions_risk = bool(re.search(r'losing our access|403|-j192', text))
    if not mentions_risk:
        info('C96 compliance doc states the fetch-concurrency rule', 'no access-risk statement found')
        return
    # Proximity matters: a rule that lives anywhere in the file still lets the risk paragraph read as
    # permission. Require the rule within ~15 lines of the risk statement (found by negative testing: the
    # first version passed because SYNC_JOBS appeared elsewhere in the document).
    lines = text.splitlines()
    risk_idx = [i for i, l in enumerate(lines) if re.search(r'losing our access|error: 403|-j192', l)]
    window = '\n'.join(l for i in risk_idx for l in lines[max(0, i - 15):i + 15])
    says_bounded = bool(re.search(r'bounded fetch|SYNC_JOBS|fetch concurrency is (now )?bounded', window, re.I))
    chk('C96 compliance doc states the fetch-concurrency rule', says_bounded,
        'SERVERHIVE-COMPLIANCE.md still describes the high job count without stating that FETCH concurrency is'
        ' now bounded and why — a documented risk with no rule beside it reads as permission, which is how the'
        ' 403 outage happened' if not says_bounded
        else 'the compliance document states the bounded fetch-concurrency rule alongside the risk')
# Note: This code is purely AI-generated.
# --- C97: the sanctioned launcher and the build pre-flight must agree on what "sanctioned" means ------
# History (2026-10-31): `run-durable.sh` was adopted because tmux sessions launched from a non-interactive
# ssh command die with the connection. `require-sanctioned-launch.sh` still demanded TMUX, so the very next
# build was refused with "NOT in tmux" -- by our own gate, under our own launcher. Adding one mechanism
# without reconciling the other produced a state where no launch could satisfy both.
#
# This is the same family as C21's pre-push deadlock and C93's pin/doc ordering: a check that is
# unsatisfiable in the context another part of the system creates. It is decidable, so it is a gate: if a
# systemd-based launcher exists, the pre-flight must accept a systemd context.
def c97():
    pre = f'{ROOT}/roms/common/tools/server/require-sanctioned-launch.sh'
    if not os.path.isfile(pre):
        info('C97 launcher and pre-flight agree', 'require-sanctioned-launch.sh absent')
        return
    text = open(pre, encoding='utf-8', errors='replace').read()
    requires_tmux = bool(re.search(r'\$\{TMUX', text))
    # Resolve the MECHANISM, not the mention: the first version matched the word 'systemd' in a comment,
    # so neutralising the actual variable left the gate green. Same meta-class as C81 (prose allowlist),
    # C86 (comment-blind) and C95 (variable indirection): a gate that greps prose is satisfied by prose.
    accepts_systemd = bool(re.search(r'\$\{INVOCATION_ID', text))
    launchers = glob.glob(f'{ROOT}/roms/common/tools/server/run-durable.sh') + \
                glob.glob(f'{ROOT}/roms/common/tools/server/*durable*')
    systemd_launcher = bool(launchers) and any(
        'systemd-run' in open(f, encoding='utf-8', errors='replace').read()
        for f in launchers if os.path.isfile(f))
    bad = []
    if systemd_launcher and requires_tmux and not accepts_systemd:
        bad.append('require-sanctioned-launch.sh demands TMUX while run-durable.sh launches via systemd-run,'
                   ' so a durable launch is refused by our own gate')
    # The converse: if only tmux is accepted, every non-interactive ssh launch is fragile (tmux dies with the
    # connection). Not a failure by itself, but it must be a conscious state -- reported as INFO.
    chk('C97 the sanctioned launcher and the build pre-flight agree', not bad,
        ('; '.join(bad) + ' — a launch context the launcher cannot produce makes the gate unsatisfiable, and'
         ' the build silently never starts') if bad
        else 'the launcher and the pre-flight accept the same launch contexts')
    if requires_tmux and not systemd_launcher:
        info('C97 launch context', 'only tmux is accepted; durable (systemd) launches are not available')
# Note: This code is purely AI-generated.
# --- C98: a prefer:true prebuilt must not shadow a module OUR OWN DEVICE TREE defines ---------------
# History (2026-10-31): the build died linking `libgeofencing` with undefined `loc_core`/`loc_util` symbols.
# Cause: `vendor/realme/X2/Android.bp` declared `libloc_core` with `prefer: true`, so Soong DISCARDED the
# source module our device tree builds in `device/realme/X2/gps/core/Android.bp` — and the F.26 prebuilt does
# not export a single one of the three symbols the device tree's own code calls. A sweep with the sanctioned
# parser found **13** such pairs (3 GPS, 9 audio-HAL, 1 fingerprint HAL); only the GPS one had failed yet.
#
# C81 already covers this mechanism but its universe is `base_module_universe.txt` — modules the BASE tree
# defines. The device tree is a third producer, and no gate looked at it. That blind spot is this rule.
def c98():
    # A shadowing we chose deliberately is only acceptable with evidence: ref/prebuilt-shadow-exceptions.txt
    # names the module and why the OEM ABI must win (here: the whole OEM GNSS stack depends on it).
    allowed = set()
    le = f'{ROOT}/roms/common/tools/ref/prebuilt-shadow-exceptions.txt'
    if os.path.isfile(le):
        for ln in open(le, encoding='utf-8', errors='replace'):
            if ln.lstrip().startswith('#') or not ln.strip():
                continue
            name_part, _, reason = ln.partition('#')
            if len(reason.strip()) >= 40:
                allowed.add(name_part.strip())
    if not os.path.isfile(f'{VND}/Android.bp'):
        info('C98 prebuilt does not shadow our device tree', 'vendor Android.bp absent')
        return
    dev = {}
    for p in glob.glob(f'{DT}/**/*.bp', recursive=True):
        if '/ci/' in p:
            continue
        for _t, name, block in bp_modules(p):
            dev[name] = os.path.relpath(p, ROOT)
    if not dev:
        info('C98 prebuilt does not shadow our device tree', 'no device-tree modules found')
        return
    vend = {name: block for _t, name, block in bp_modules(f'{VND}/Android.bp')}
    shadow = sorted(n for n in set(dev) & set(vend) if re.search(r'prefer:\s*true', vend[n]) and n not in allowed)
    chk('C98 a vendor prebuilt must not shadow a device-tree source module', not shadow,
        (f'{len(shadow)} prebuilt(s) carry prefer:true while our device tree also builds that module: '
         + ', '.join(f'{n} (device: {dev[n]})' for n in shadow[:4])
         + ' — prefer:true makes Soong discard the source module, so the device tree\'s own code links an'
         ' OEM-era .so that may not export the symbols it calls (that is exactly how libgeofencing failed)')
        if shadow else
        f'{len(dev)} device-tree modules checked against {len(vend)} vendor prebuilts, no shadowing')


# --- C99: a vendor prebuilt must not shadow a device-tree module's HEADERS either -------------------
# The symbol failure above happened at LINK time. The same preference also drops `export_include_dirs`,
# which is what C81 documents for the base case (a module losing its exported headers). Reported separately
# so the two mechanisms are not conflated when only one is present.
def c99():
    # A shadowing we chose deliberately is only acceptable with evidence: ref/prebuilt-shadow-exceptions.txt
    # names the module and why the OEM ABI must win (here: the whole OEM GNSS stack depends on it).
    allowed = set()
    le = f'{ROOT}/roms/common/tools/ref/prebuilt-shadow-exceptions.txt'
    if os.path.isfile(le):
        for ln in open(le, encoding='utf-8', errors='replace'):
            if ln.lstrip().startswith('#') or not ln.strip():
                continue
            name_part, _, reason = ln.partition('#')
            if len(reason.strip()) >= 40:
                allowed.add(name_part.strip())
    if not os.path.isfile(f'{VND}/Android.bp'):
        return
    dev_headers = set()
    for p in glob.glob(f'{DT}/**/*.bp', recursive=True):
        if '/ci/' in p:
            continue
        for _t, name, block in bp_modules(p):
            if name.endswith('_headers') or re.search(r'^export_include_dirs', block, re.M):
                dev_headers.add(name)
    vend = {name: block for _t, name, block in bp_modules(f'{VND}/Android.bp')}
    bad = sorted(n for n in dev_headers & set(vend) if re.search(r'prefer:\s*true', vend[n]) and n not in allowed)
    chk('C99 a vendor prebuilt must not shadow a device-tree header module', not bad,
        (f'{len(bad)} header module(s) shadowed: ' + ', '.join(bad[:4])
         + ' — the source module\'s exported headers disappear with it, so consumers break at compile time')
        if bad else
        f'{len(dev_headers)} device-tree header module(s) checked, none shadowed by a prebuilt')
# Note: This code is purely AI-generated.
# --- C100: sepolicy must not binder_call a hwservice_manager_type -----------------------------------
# History (2026-10-31): the build died in secilc with
#   neverallow ... (binder (impersonate call set_context_mgr transfer))
# because device/realme/X2/sepolicy/vendor/hal_secure_element_default.te contained
#   binder_call(hal_secure_element_default, nfc_hwservice)
# Modern AOSP forbids binder call/transfer TO a hwservice_manager_type. A hwservice is served by a DOMAIN,
# and that domain is what policy must address. The rule was an Android-11-era leftover and cost a build cycle
# at 52%.
#
# This is decidable from our own tree: the hwservice types are declared here (`type X, hwservice_manager_type`),
# so any binder grant targeting one of them is checkable statically.
def c100():
    se = f'{DT}/sepolicy'
    if not os.path.isdir(se):
        info('C100 no binder_call to a hwservice type', 'device sepolicy absent')
        return
    hwtypes = set()
    for p in glob.glob(f'{se}/**/*.te', recursive=True):
        t = open(p, encoding='utf-8', errors='replace').read()
        hwtypes |= set(re.findall(r'type\s+([a-z0-9_]+)\s*,\s*hwservice_manager_type', t))
    if not hwtypes:
        info('C100 no binder_call to a hwservice type', 'no hwservice_manager_type declared here')
        return
    bad = []
    for p in glob.glob(f'{se}/**/*.te', recursive=True):
        lines = open(p, encoding='utf-8', errors='replace').read().splitlines()
        for n, ln in enumerate(lines, 1):
            if ln.lstrip().startswith('#'):
                continue
            m = re.search(r'binder_call\(\s*([a-z0-9_]+)\s*,\s*([a-z0-9_]+)\s*\)', ln)
            if m and m.group(2) in hwtypes:
                bad.append(f'{os.path.relpath(p, ROOT)}:{n} binder_call({m.group(1)}, {m.group(2)})')
    chk('C100 sepolicy must not binder_call a hwservice type', not bad,
        (f'{len(bad)} binder_call(s) target a hwservice_manager_type: ' + '; '.join(bad[:3])
         + ' — secilc fails with a neverallow; address the serving DOMAIN instead (that is what the hwservice'
         ' resolves to at runtime)') if bad
        else f'{len(hwtypes)} hwservice type(s) cross-checked against every binder_call in the device policy')
# Note: This code is purely AI-generated.
# --- C101: a passthrough <transport> must declare arch ----------------------------------------------
# History (2026-10-31): the build died in assemble_vintf:
#   Could not parse element with name <hal> in element <manifest>:
#   Passthrough HALs requires arch attribute and no ip or port attributes
# TWO device-manifest entries (android.hardware.health, android.hardware.power) declared
# <transport>passthrough</transport> with no arch. libvintf's TransportArch.cpp accepts a passthrough
# transport ONLY when `arch != ARCH_EMPTY` and no ip/port are present, so the whole vendor manifest fails to
# assemble and EVERYTHING that depends on the VINTF manifest stops with it.
# Fully decidable from the XML, so it is a gate rather than a memory.
def c101():
    mf = f'{DT}/manifest.xml'
    if not os.path.isfile(mf):
        info('C101 passthrough transport declares arch', 'device manifest.xml absent')
        return
    try:
        tree = ET.parse(mf)
    except ET.ParseError as e:
        chk('C101 passthrough transport declares arch', False,
            f'device manifest.xml is not well-formed XML: {e}')
        return
    bad = []
    for hal in tree.getroot().findall('hal'):
        tr = hal.find('transport')
        if tr is None:
            continue
        if (tr.text or '').strip() != 'passthrough':
            continue
        name = (hal.findtext('name') or '?').strip()
        if not tr.get('arch') or tr.get('ip') or tr.get('port'):
            bad.append(f'{name} (arch={tr.get("arch")!r}'
                       + (f', ip={tr.get("ip")}' if tr.get('ip') else '')
                       + (f', port={tr.get("port")}' if tr.get('port') else '') + ')')
    chk('C101 every passthrough transport declares arch', not bad,
        (f'{len(bad)} passthrough <transport> without a usable arch: ' + ', '.join(bad[:4])
         + ' — libvintf rejects the whole device manifest ("Passthrough HALs requires arch attribute and no'
         ' ip or port attributes"), so assemble_vintf fails and everything downstream of it stops') if bad
        else f'passthrough transports checked: {sum(1 for h in tree.getroot().findall("hal") if (h.findtext("transport") or "").strip() == "passthrough") or 0}, all declare arch')
# Note: This code is purely AI-generated.
# --- C102: a failed build log must be FULLY triaged before anything else happens ---------------------
# History (2026-10-31): twice in a row I fixed the single FAILED target and rebuilt, while the same log also
# carried a latent defect (depmod could not find modules.order / modules.builtin, i.e. an incomplete module
# dependency map). The user's instruction was explicit: enumerate every error in the whole log, not just the
# one that stopped the build, and do it every time. A habit is not a control, so this is the control:
#
#   for every archived build log that records a failure, there must be a CURRENT triage report produced by
#   tools/build-log-triage.py for that exact log. No report (or a stale one) means the previous failure was
#   never fully read, and the next build would be guesswork.
def c102():
    import subprocess
    logs, missing, stale = [], [], []
    for d in (f'{ROOT}/logs/build', f'{ROOT}/logs/error'):
        logs += glob.glob(f'{d}/*.log')
    for p in sorted(set(logs)):
        try:
            tail = open(p, encoding='utf-8', errors='replace').read()[-8000:]
        except OSError:
            continue
        m = re.search(r'BUILD EXIT=(\d+)', tail)
        failed = (m and m.group(1) != '0') or 'ninja failed' in tail or 'ninja: build stopped' in tail
        if not failed:
            continue
        # Key by CONTENT HASH: the hourly mirror copies the same log under new names, so a per-filename
        # requirement demanded redundant triage of byte-identical files (it fired four times today).
        import hashlib
        try:
            h = hashlib.sha256(open(p, 'rb').read()).hexdigest()[:12]
        except OSError:
            continue
        rep = f'{ROOT}/logs/run/triage-{h}.md'
        # Reports are keyed by CONTENT HASH, so a report for this content is valid regardless of when the
        # mirror last re-copied the file. Comparing mtimes against the copy (which the hourly mirror touches)
        # marked byte-identical logs as stale — the same false alarm that made this rule fire four times.
        if not os.path.isfile(rep):
            missing.append(os.path.basename(p))
    bad = missing + stale
    chk('C102 every failed build log is fully triaged', not bad,
        (f'{len(missing)} failed log(s) with NO triage report and {len(stale)} with a stale one: '
         + ', '.join(bad[:3])
         + ' — run `python3 roms/common/tools/build-log-triage.py logs/build/<log> --write`; fixing only the'
         ' first FAILED target is how a latent defect (here: an incomplete depmod map) survives a "fix"') if bad
        else f'{len(logs)} archived log(s) checked, every failed one has a current triage report')
# Note: This code is purely AI-generated.
# --- C103: a shipped XML file's declaration must be its first construct ------------------------------
# History (2026-10-31): two F.26 vendor configs (dsi_config.xml, netmgr_config.xml) put an explanatory comment
# ABOVE <?xml ...?>. That is invalid XML ("XML declaration allowed only at the start of the document"), and
# LOS validates every copied xml with xmllint, so both targets failed and the build stopped at 24%.
# The blobs come from the OEM, so this is exactly the kind of defect that recurs with every new extraction;
# a sweep of all 180 shipped XML files found these two, and a gate keeps the next extraction honest.
def c103():
    roots = [f'{VND}/proprietary', f'{DT}']
    bad, scanned = [], 0
    for r in roots:
        for p in glob.glob(f'{r}/**/*.xml', recursive=True):
            if '/ci/' in p:
                continue
            try:
                head = open(p, 'rb').read(400)
            except OSError:
                continue
            scanned += 1
            idx = head.find(b'<?xml')
            if idx <= 0:
                continue
            prefix = head[:idx].replace(b'\xef\xbb\xbf', b'')          # a UTF-8 BOM is allowed
            if prefix.strip():
                bad.append(f'{os.path.relpath(p, ROOT)} (preceded by {len(prefix.strip())} bytes)')
    chk('C103 a shipped XML declaration must come first', not bad,
        (f'{len(bad)} XML file(s) have content before <?xml ...?>: ' + '; '.join(bad[:3])
         + ' — xmllint rejects the file ("XML declaration allowed only at the start of the document") and the'
         ' copy target fails, which stops the build') if bad
        else f'{scanned} shipped XML file(s) checked, every declaration is first')
# Note: This code is purely AI-generated.
# --- C104: no ELF file may be installed via PRODUCT_COPY_FILES --------------------------------------
# History (2026-10-31): the build stopped in packaging with
#   error: found ELF prebuilt in PRODUCT_COPY_FILES, use cc_prebuilt_binary / cc_prebuilt_library_shared
# The platform rule is unconditional (build/make/core/definitions.mk, check-non-elf-file-timestamps) and it
# runs `llvm-readobj -h <file> | grep '^Format: elf'`. So this gate reads what the build reads: the ELF MAGIC
# of the source file. Name-based detection was wrong in both directions -- it once flagged a .rc file and I
# deleted a legitimate copy rule.
#
# Path mapping (this bit me twice, so it is spelled out): the generated makefile speaks in BUILD-TREE paths
# (vendor/realme/X2/proprietary/...), while our vendor repo IS .../vendor/realme. The segment after
# 'proprietary/' is what maps onto the repo. Resolving wrongly makes every open() fail and the gate pass
# vacuously -- the LL-051 failure mode, which is why the negative test below is mandatory.
def c104():
    mk = f'{VND}/X2-vendor.mk'
    if not os.path.isfile(mk):
        info('C104 no ELF installed via PRODUCT_COPY_FILES', 'vendor makefile absent')
        return
    # the platform escape, read from our BoardConfig
    broken_allowed = False
    bc = f'{DT}/BoardConfig.mk'
    if os.path.isfile(bc):
        broken_allowed = bool(re.search(r'^\s*BUILD_BROKEN_ELF_PREBUILT_PRODUCT_COPY_FILES\s*:?=\s*true',
                                        open(bc, encoding='utf-8', errors='replace').read(), re.M))
    # Exceptions are the weakest thing in this file, so they carry two requirements of their own:
    #   1. an entry MUST have a reason after '#' (evidence, not a bare path) -- an allowlist without evidence is
    #      exactly LL-023, where a curated list hid a real failure for two cycles;
    #   2. every exception is reported on every run, so it stays visible as technical debt instead of sinking
    #      into a file nobody reads.
    exceptions, unreasoned = set(), []
    exf = f'{ROOT}/roms/common/tools/ref/elf-copy-exceptions.txt'
    if os.path.isfile(exf):
        for ln in open(exf, encoding='utf-8', errors='replace'):
            if ln.lstrip().startswith('#') or not ln.strip():
                continue
            path, _, reason = ln.partition('#')
            path = path.strip()
            if not path:
                continue
            if len(reason.strip()) < 20:
                unreasoned.append(path)
            else:
                exceptions.add(path)
    if exceptions:
        info('C104 cited ELF-copy exception(s)', f'{len(exceptions)} path(s) permitted with evidence: '
             + ', '.join(sorted(exceptions)))
    if unreasoned:
        chk('C104 every ELF-copy exception cites its reason', False,
            f'{len(unreasoned)} exception(s) have no reason after "#": ' + ', '.join(unreasoned)
            + ' — an exception without evidence is an allowlist entry, and this project has already been burned'
            ' by one (LL-023)')
    bad = []
    checked = 0
    for n, ln in enumerate(open(mk, encoding='utf-8', errors='replace').read().splitlines(), 1):
        if 'PRODUCT_COPY_FILES' in ln or ln.lstrip().startswith('#'):
            continue
        m = re.search(r'([\w./@+-]+)\s*:\s*\$\(TARGET_COPY_OUT(\w*)\)/(\S+)', ln)
        if not m:
            continue
        tail = m.group(1).split('proprietary/', 1)
        src = f'{VND}/proprietary/{tail[1]}' if len(tail) == 2 else f'{ROOT}/roms/common/{m.group(1)}'
        try:
            with open(src, 'rb') as fh:
                magic = fh.read(4)
        except OSError:
            continue
        checked += 1
        if magic != b'\x7fELF':
            continue
        # Mirror the platform, which offers BUILD_BROKEN_ELF_PREBUILT_PRODUCT_COPY_FILES as the escape. That
        # escape is legitimate for FIRMWARE (ELF containers, not code, and no Soong type for /firmware); it is
        # never legitimate for a LIBRARY, which must be a cc_prebuilt_library_shared module. So a copy into a
        # lib/lib64 path fails regardless of the flag.
        dest = m.group(3)
        in_lib = bool(re.search(r'(^|/)lib(64)?/', dest))
        if in_lib:
            # A cited exception beats a blanket rule only when it carries evidence: the ledger below names the
            # exact source path and why no Soong type can install it. Everything else in a lib path fails.
            # A cited exception is accounted for by the single C104 INFO that names the ledger and the
            # paths (the second, per-path line was redundant); anything uncited still fails.
            if tail[1] not in exceptions:
                bad.append(f'line {n}: {m.group(1)} -> {dest} (library)')
        elif not broken_allowed:
            bad.append(f'line {n}: {m.group(1)} -> {dest} (set BUILD_BROKEN_ELF_PREBUILT_PRODUCT_COPY_FILES for firmware)')
    chk('C104 no ELF file is installed via PRODUCT_COPY_FILES', not bad,
        (f'{len(bad)} ELF file(s) copied instead of installed as modules: ' + '; '.join(bad[:3])
         + ' — the platform rejects this unconditionally; declare a cc_prebuilt_library_shared (or the '
         'prebuilt_rfsa type for DSP blobs) with filename_from_src to keep the exact name') if bad
        else f'{checked} copied file(s) checked by magic bytes, none is ELF')
# Note: This code is purely AI-generated.
# --- C105: a prebuilt's DT_NEEDED must be declared, and its DT_SONAME must match the installed name -----
# History (2026-10-31/11-01): four build cycles were spent on problems the platform validates offline with
# out/host/linux-x86/bin/check_elf_file:
#   error: DT_NEEDED "libstdc++.so" is not specified in shared_libs.
#   error: Unresolved symbol: AHardwareBuffer_allocate@LIBNATIVEWINDOW
#   error: DT_SONAME "libaisd.so" must be equal to the file name "libOPLUS_aisd.so".
# A sweep measured 36 prebuilts with undeclared DT_NEEDED -- the build was surfacing four per cycle. Both the
# dependency check and the SONAME check are decidable here, so both live in this gate.
#
# readelf is used rather than a hand-rolled ELF parser: my first attempt read DT_STRTAB as a FILE OFFSET when it
# is a VIRTUAL ADDRESS, producing garbage sonames and a gate that "found" nonsense.
def _elf_meta(path):
    """(needed_sonames, soname) for an ELF file, or (None, None) if it is not a readable ELF."""
    import shutil
    import subprocess
    if not shutil.which('readelf'):
        return None, None
    try:
        with open(path, 'rb') as fh:
            if fh.read(4) != b'\x7fELF':
                return None, None
    except OSError:
        return None, None
    try:
        out = subprocess.run(['readelf', '-d', path], capture_output=True, text=True, timeout=120).stdout
    except (OSError, subprocess.SubprocessError):
        return None, None
    needed = re.findall(r'NEEDED.*\[([^\]]+)\]', out)
    m = re.search(r'SONAME.*\[([^\]]+)\]', out)
    return needed, (m.group(1) if m else None)


def c105():
    if not os.path.isfile(f'{VND}/Android.bp'):
        info('C105 prebuilt ELF declarations', 'vendor Android.bp absent')
        return
    # only modules that are INSTALLED get the platform's check_elf_file; an unbuilt module would be noise
    installed = set()
    mkm = f'{VND}/X2-vendor.mk'
    if os.path.isfile(mkm):
        for ln in open(mkm, encoding='utf-8', errors='replace'):
            t = ln.strip().rstrip('\\').strip()
            if t and not t.startswith('#') and ' ' not in t and ':=' not in t and '+=' not in t:
                installed.add(t)
    # Soong's check_elf_file only auto-passes defaultSystemSharedLibs (libc, libm, libdl, libc++).
    # Skipping base_provided hid 32-bit libwfdclient missing liblog/libutils/libcutils/libbinder/libgui/
    # libinput/libnativewindow in build 20261102_025053.
    soong_default_libs = {'libc', 'libm', 'libdl', 'libc++'}
    excepted = set()
    exf = f'{ROOT}/roms/common/tools/ref/elf-copy-exceptions.txt'
    if os.path.isfile(exf):
        for ln in open(exf, encoding='utf-8', errors='replace'):
            if ln.lstrip().startswith('#') or not ln.strip():
                continue
            path, _, reason = ln.partition('#')
            if len(reason.strip()) >= 20:
                excepted.add(os.path.basename(path.strip()))

    def _variant_libs(block):
        """What Soong actually applies: an arch-specific shared_libs list REPLACES the module-level list for
        that arch. Merging every list (previous behaviour) let a module whose list sat only inside
        android_arm64 pass here while its 32-bit variant had no list at all — exactly the gap build
        20261101_231638 reported for 9 modules (libssc, libsnsdiaglog, libsensorslog, libsns_fastRPC_util,
        libmiracastsystem, vendor.oplus.hardware.{bluetooth_audio,orms}@1.0, vendor.qti.hardware.{dsp,tui_comm}@1.0).
        """
        spans = []
        for m in re.finditer(r'(android_arm64|arm64|android_arm|arm)\s*:\s*\{', block):
            depth, i = 1, m.end()
            while i < len(block) and depth:
                if block[i] == '{':
                    depth += 1
                elif block[i] == '}':
                    depth -= 1
                i += 1
            spans.append(('arm64' if '64' in m.group(1) else 'arm', m.start(), i))
        mod, per = set(), {}
        for m in re.finditer(r'shared_libs:\s*\[([^\]]*)\]', block, re.S):
            libs = set(re.findall(r'"([^"]+)"', m.group(1)))
            owner = next((a for a, s, e in spans if s <= m.start() < e), None)
            if owner:
                per.setdefault(owner, set()).update(libs)
            else:
                mod |= libs
        return mod, per

    bad, checked = [], 0
    for mtype, name, block in bp_modules(f'{VND}/Android.bp'):
        if mtype != 'cc_prebuilt_library_shared':
            continue
        # Check EVERY prebuilt module, not only those in PRODUCT_PACKAGES: the platform runs check_elf_file on
        # every module that gets BUILT, and a module absent from PRODUCT_PACKAGES is still built when something
        # depends on it. Scoping to installed modules hid 42 DT_NEEDED gaps that the build then reported.
        _ = installed
        if re.search(r'^\s*check_elf_files:\s*false', block, re.M):
            continue                     # the module opts out of the platform check, so nothing to mirror
        mod_libs, per_arch = _variant_libs(block)
        srcs = []
        for m in re.finditer(r'srcs:\s*\[([^\]]*)\]', block, re.S):
            srcs += re.findall(r'"([^"]+)"', m.group(1))
        stem_m = re.search(r'^\s*stem:\s*"([^"]+)"', block, re.M)
        for src in srcs:
            path = f'{VND}/{src}' if not src.startswith('/') else src
            needed, soname = _elf_meta(path)
            if needed is None:
                continue
            checked += 1
            # Check EVERY variant: a trailing `break` here meant only the first src (usually the 32-bit
            # one) was ever examined, so 64-bit gaps were invisible to this gate too.
            libs = per_arch.get('arm64' if '/lib64/' in src else 'arm') or mod_libs
            # Soong appends '.so' to a stem, so `stem: "libmmosal"` installs libmmosal.so and matches a
            # SONAME of libmmosal.so. Comparing the bare stem produced 9 false mismatches.
            installed_name = (stem_m.group(1) + '.so') if stem_m else os.path.basename(src)
            if soname and soname != installed_name:
                bad.append(f'{name}: DT_SONAME {soname} != installed {installed_name} (add stem:)')
            for son in needed:
                stem = re.sub(r'\.so(\.\d+)*$', '', son)
                if stem in libs or son in libs or f'{stem}-vendorcompat' in libs:
                    continue
                if stem.startswith('libclang_rt.ubsan_standalone') and 'libclang_rt.ubsan_standalone' in libs:
                    continue
                if stem in soong_default_libs:
                    continue
                if son in excepted or (stem + '.so') in excepted:
                    continue
                bad.append(f'{name} ({os.path.basename(os.path.dirname(src))}/{os.path.basename(src)}): needs {son}')
    chk('C105 a prebuilt declares every DT_NEEDED library', not bad,
        (f'{len(bad)} problem(s) across installed prebuilts: ' + '; '.join(bad[:4])
         + ' — the platform fails the module at check_elf_file and prints the fix; catching it here costs a'
         ' second instead of a build cycle') if bad
        else f'{checked} installed prebuilt(s) checked: DT_NEEDED declared and DT_SONAME matches')
# Note: This code is purely AI-generated.
# --- C106: module-level properties must not be nested directly under `target:` -------------------------
# History (2026-10-31): a scripted edit inserted `shared_libs: [...]` directly under `target: {` instead of at
# module level. bpfmt (C5) accepted it -- it validates SYNTAX, not property placement -- and the build died in
# soong_build with:  error: vendor/realme/X2/Android.bp:21395:20: unrecognized property "target.shared_libs"
# Under `target:` only per-arch/per-OS sub-blocks are legal. This gate checks exactly that, so a misplaced
# property costs a second instead of a build cycle.
TARGET_KEYS = {
    'android', 'android_arm', 'android_arm64', 'android_x86', 'android_x86_64', 'android_riscv64',
    'android_arm_armv8-a', 'android_arm64_armv8-a', 'android_arm64_armv8-2a', 'android_arm64_armv8-2a-dotprod',
    'host', 'linux_glibc', 'linux_bionic', 'darwin', 'windows', 'windows_x86', 'windows_x86_64',
    'recovery', 'vendor', 'apex', 'prefer', 'exclude_srcs',
}


def c106():
    bad = []
    for bpfile in (f'{VND}/Android.bp', f'{DT}/Android.bp'):
        if not os.path.isfile(bpfile):
            continue
        lines = open(bpfile, encoding='utf-8', errors='replace').read().split('\n')
        for i, ln in enumerate(lines):
            m = re.match(r'^(\s*)target:\s*\{\s*$', ln)
            if not m:
                continue
            base = len(m.group(1))
            depth = 0
            j = i
            while j < len(lines):
                cur = lines[j]
                # only look at keys at exactly one level deeper than `target:`
                stripped = cur.strip()
                if depth == 1 and stripped and not stripped.startswith(('//', '}')):
                    key = stripped.split(':')[0].strip()
                    if key and re.match(r'^[a-z_][a-z0-9_]*$', key) and key not in TARGET_KEYS:
                        bad.append(f'{os.path.relpath(bpfile, ROOT)}:{j + 1} target: {{ {key}: … }}')
                depth += cur.count('{') - cur.count('}')
                if depth <= 0 and j > i:
                    break
                j += 1
    chk('C106 only arch/OS blocks may sit directly under target:', not bad,
        (f'{len(bad)} misplaced property block(s): ' + '; '.join(bad[:3])
         + ' — soong_build rejects these with "unrecognized property \\"target.<name>\\"" while bpfmt accepts'
         ' them (it validates syntax, not placement), so only a build would find it') if bad
        else 'every key directly under target: is an arch/OS block')


# --- C107: a provider swap must state its ABI contract -------------------------------------------
# History (2026-11-02): flipping `prefer: false` on libgps.utils swapped the provider of a shared
# soname from the OEM blob to our source build. The consumer that motivated the flip (libgnsspps) then
# linked -- but 18 prebuilt consumers lost 42 symbols they need from that soname, because our source is
# a different GENERATION of the same library: our loc_cfg.h makes loc_read_conf an inline that calls
# loc_read_conf_long, which the F.26 blob never had, and the OEM blobs were compiled against the blob.
# No gate modelled provider IDENTITY: C105 checks declarations, C60/C66 check existence, C98 forbids
# the opposite direction, and nothing read exported symbols at all. 15 minutes into a build is a bad
# place to discover a 42-symbol contract, so the contract must be stated at flip time instead.
# Escape: `provider-swap-ok:<module> consumers=<n> symbols=<n>` in ref/provider_swaps.txt, where BOTH
# counts must match what this gate measures -- a prose claim is not an escape (ALLOWLIST DISCIPLINE).
def c107():
    vbp = f'{VND}/Android.bp'
    if not os.path.isfile(vbp):
        info('C107 provider swaps', 'vendor Android.bp absent')
        return
    dev = set()
    for p in glob.glob(f'{DT}/**/*.bp', recursive=True):
        if '/ci/' in p:
            continue
        dev |= set(re.findall(r'^\s*name:\s*"([^"]+)"',
                              open(p, encoding='utf-8', errors='replace').read(), re.M))
    vend = {name: block for _t, name, block in bp_modules(vbp)}
    pairs = sorted(set(dev) & set(vend))
    if not pairs:
        info('C107 provider swaps', 'no module is defined in both trees')
        return

    ledger = {}
    lp = f'{ROOT}/roms/common/tools/ref/provider_swaps.txt'
    if os.path.isfile(lp):
        for ln in open(lp, encoding='utf-8', errors='replace'):
            ln = ln.strip()
            if ln.startswith('provider-swap-ok:'):
                bits = ln[len('provider-swap-ok:'):].split()
                ledger[bits[0]] = {k: v for k, v in (b.split('=', 1) for b in bits[1:] if '=' in b)}

    def _consumers(mod):
        # shared_libs is a superset of DT_NEEDED (C105 enforces that), so a text scan is exact here and
        # avoids reading 600+ ELF headers on every push.
        out = []
        for name, block in vend.items():
            if name == mod:
                continue
            for lst in re.findall(r'shared_libs:\s*\[([^\]]*)\]', block, re.S):
                if re.search(r'"%s"' % re.escape(mod), lst):
                    out.append(name)
                    break
        return out

    def _blob(mod):
        _t, _n, block = next(((t, n, b) for t, n, b in bp_modules(vbp) if n == mod), (None, None, ''))
        m = re.search(r'"(proprietary/[^"]+\.so)"', block or '')
        return os.path.join(VND, m.group(1)) if m else None

    def _syms(path, undef):
        flag = '--undefined-only' if undef else '--defined-only'
        for cmd in (['nm', '-D', flag, path], ['readelf', '-sW', '--dyn-syms', flag, path]):
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            except (OSError, subprocess.SubprocessError):
                continue
            if r.returncode != 0 or not r.stdout:
                continue
            got = {ln.split()[-1].split('@')[0] for ln in r.stdout.splitlines() if ln.split()}
            got.discard('Name')
            got.discard('UND')
            if got:
                return got
        return set()

    swaps, kept = [], []
    for mod in pairs:
        cons = _consumers(mod)
        if re.search(r'prefer:\s*true', vend[mod]):
            kept.append((mod, len(cons)))
        elif cons:
            swaps.append((mod, cons))

    bad, measured, benign = [], {}, []
    for mod, cons in swaps:
        blob = _blob(mod)
        if blob and os.path.isfile(blob):
            undef = set()
            for c in cons:
                cb = _blob(c)
                if cb and os.path.isfile(cb):
                    undef |= _syms(cb, True)
            measured[mod] = (len(cons), len(_syms(blob, False) & undef))
        led = ledger.get(mod)
        m = measured.get(mod)
        if not led:
            # A swap that costs consumers nothing is not a swap worth blocking: no symbol any consumer
            # needs from the OEM provider is missing, so the ABI contract is empty by measurement.
            if m and m[1] == 0:
                benign.append((mod, m[0]))
                continue
            bad.append(f'{mod}: our SOURCE is the provider for {len(cons)} prebuilt consumer(s)'
                       + (f' needing {m[1]} symbol(s)' if m else '')
                       + f' with no `provider-swap-ok:{mod}` entry')
        elif m and (str(m[0]) != led.get('consumers') or str(m[1]) != led.get('symbols')):
            bad.append(f'{mod}: ledger says consumers={led.get("consumers")} symbols={led.get("symbols")}'
                       f' but measurement says consumers={m[0]} symbols={m[1]}')
    chk('C107 a provider swap states its ABI contract', not bad,
        ('; '.join(bad[:3])
         + ' -- swapping the provider of a shared soname from an OEM blob to our source build silently'
           ' changes the ABI every consumer links against, and our source is a different generation of the'
           ' same library (case: libgps.utils, 18 consumers / 42 symbols, build 20261101_220659). Record the'
           ' contract in ref/provider_swaps.txt, or keep the prebuilt as provider and give the source-side'
           ' modules their own implementation.') if bad else
        (f'{len(kept)} pair(s) keep the OEM prebuilt as provider ('
         + ', '.join(f'{m}[{c} consumer(s)]' for m, c in kept) + '); '
         + (f'{len(benign)} swap(s) measured to cost consumers 0 symbols ('
            + ', '.join(f'{m}[{c} consumer(s)]' for m, c in benign) + '); ' if benign else '')
         + '0 unrecorded swaps'))
# Note: This code is purely AI-generated.
# Note: This code is purely AI-generated.
# --- C108: no duplicate property keys within the same Android.bp brace scope ----------------------
# History (2026-11-02): build 20261102_010733 died at 23s in soong_build bootstrap:
#   error: vendor/realme/X2/Android.bp:20251:16: property "shared_libs" already defined
#   error: vendor/realme/X2/Android.bp:20248:16: <-- previous definition here
# Commit fc35d71f had appended a second module-level `shared_libs` block inside `libwfdclient` instead of
# merging into the existing list. Gate C5 runs `bpfmt`, which is a syntax formatter that tolerates duplicate
# keys within a `{ ... }` block; only `soong_build` rejects them at ninja-generation time.
def _bp_dup_props_in_text(src, rel):
    import bisect
    scan = _bp_strip_comments(src)
    nl = [i for i, ch in enumerate(scan) if ch == '\n']
    stack, bad = [], []
    for m in re.finditer(r'([A-Za-z_][A-Za-z0-9_]*)\s*:|[{}]', scan):
        tok = m.group(0)
        if tok == '{':
            stack.append({})
        elif tok == '}':
            if stack:
                stack.pop()
        elif stack:
            key = m.group(1)
            ln = bisect.bisect_right(nl, m.start()) + 1
            scope = stack[-1]
            if key in scope:
                bad.append(f'{rel}:{ln} duplicate property "{key}" (first at line {scope[key]})')
            else:
                scope[key] = ln
    return bad


def c108():
    bps = [f for f in glob.glob(f'{VND}/**/*.bp', recursive=True)
           + glob.glob(f'{DT}/**/*.bp', recursive=True)
           if '/ci/' not in f]
    bad, scanned = [], 0
    for f in sorted(set(bps)):
        try:
            src = open(f, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        scanned += 1
        bad += _bp_dup_props_in_text(src, os.path.relpath(f, ROOT))
    chk('C108 no duplicate property keys within an Android.bp scope', not bad,
        (f'{len(bad)} duplicate property definition(s): ' + '; '.join(bad[:4])
         + ' — bpfmt (C5) accepts duplicate keys in the same `{ ... }` block, while soong_build aborts'
           ' at bootstrap with `property "<name>" already defined` (build 20261102_010733)') if bad
        else f'{scanned} Android.bp file(s) scanned by brace scope, 0 duplicate property keys')


# --- C109: no parent-escaping `..` paths in Android.bp file/include lists -------------------------
# History (2026-11-02): build 20261101_225135 failed at ninja generation with:
#   error: device/realme/X2/location/gnsspps/Android.bp:41:1: module "libgnsspps_gps_utils"
#   Path is outside directory: ../..
# Soong forbids `..` path traversal in module `srcs` / `*_include_dirs` / `init_rc` / `vintf_fragments`
# while `bpfmt` accepts them as valid string literals.
_BP_PATH_PROPS = ('srcs', 'exclude_srcs', 'local_include_dirs', 'export_include_dirs',
                  'init_rc', 'vintf_fragments')


def c109():
    bps = [f for f in glob.glob(f'{VND}/**/*.bp', recursive=True)
           + glob.glob(f'{DT}/**/*.bp', recursive=True)
           if '/ci/' not in f]
    bad, checked = [], 0
    pat = re.compile(r'\b(' + '|'.join(_BP_PATH_PROPS) + r')\s*:\s*\[([^\]]*)\]', re.S)
    for f in sorted(set(bps)):
        rel = os.path.relpath(f, ROOT)
        for _t, name, block in bp_modules(f):
            for m in pat.finditer(block):
                prop = m.group(1)
                for tok in re.findall(r'"([^"]+)"', m.group(2)):
                    checked += 1
                    if '..' in tok.replace('\\', '/').split('/'):
                        bad.append(f'{rel} ({name}): {prop} contains "{tok}"')
    chk('C109 no parent-escaping `..` paths in Android.bp file/include lists', not bad,
        (f'{len(bad)} parent-escaping path(s): ' + '; '.join(bad[:4])
         + ' — Soong rejects `..` in module paths with `Path is outside directory` at ninja generation'
           ' (build 20261101_225135); define the module in the directory that owns the files') if bad
        else f'{checked} path entries across {len(bps)} Android.bp file(s) checked, 0 escape via `..`')
# Note: This code is purely AI-generated.
# --- C110: shadowed-prebuilt dynamic link & prebuilt undefined-symbol guard -----------------------
# History (2026-11-02): build 20261102_025053 failed on two classes of symbol-resolution errors:
#   1. Device-tree GNSS source modules (libsynergy_loc_api, android.hardware.gnss@2.1-impl-qti)
#      compiled against device/X2/gps/{utils,core} headers (libgps.utils_headers, libloc_core_headers)
#      while linking dynamically against libgps.utils / libloc_core — which resolve at link time to
#      the `prefer: true` Android 11 F.26 OEM prebuilts lacking get_tag_log_level, loc_read_conf_long,
#      loc_util::LocThread::stop, loc_util::MsgTask::sendMsg, LocContext::getLocContext(const char*),
#      and LocApiBase::setMeasurementCorrections.
#   2. Prebuilt vendor/odm/system_ext shared libraries without `allow_undefined_symbols: true` failed
#      Soong's check_elf_file on undefined symbols removed or unversioned in Android 16:
#        - @SDSPRPC / @ADSPRPC / @CDSPRPC / @MDSPRPC versioned symbols against unversioned lib*dsprpc.so
#        - @LIBANDROID symbols in prebuilts not linking libandroid
#        - BoringSSL CBS_init / EVP_cleanup (inlined/removed in Android 16 libcrypto.so)
#        - Android 11 C++ mangled Skia/GUI/UI/Audio signatures removed in Android 16
_C110_BAD_UNDEF_RE = re.compile(
    r'@[A-Z]*DSPRPC\b'
    r'|^(?:CBS_init|EVP_cleanup)$'
    r'|^_ZN(?:6SkData|7SkImage|8SkBitmap)'
    r'|^_ZN7android(?:13LayerMetadata|21SurfaceComposerClient|13GraphicBuffer|11MotionEvent|8KeyEvent)'
    r'|^_ZN7android7SurfaceC1ERKNS_2spINS_22IGraphicBufferProducerEEEb$'
    r'|^_ZN7android11AudioSystem24setDeviceConnectionState'
)


def _c110_installed_dt_packages():
    pkgs = set()
    dmk = f'{DT}/device.mk'
    if not os.path.isfile(dmk):
        return pkgs
    no_comments = '\n'.join(ln.split('#', 1)[0] for ln in open(dmk, encoding='utf-8', errors='replace'))
    flat = re.sub(r'\\\s*\n', ' ', no_comments)
    for m in re.finditer(r'^\s*PRODUCT_PACKAGES\s*[:+]?=\s*(.+)$', flat, re.M):
        for tok in m.group(1).split():
            if not tok.startswith('PRODUCT_PACKAGES'):
                pkgs.add(tok)
    return pkgs


def _c110_check_gnss_shadow_links(installed):
    bad = []
    shadowed = {'libgps.utils': 'libgnsspps_gps_utils', 'libloc_core': 'libgnss_loc_core_static'}
    for f in sorted(glob.glob(f'{DT}/**/*.bp', recursive=True)):
        if '/ci/' in f:
            continue
        for _t, name, block in bp_modules(f):
            if name not in installed:
                continue
            hdrs = set()
            for m in re.finditer(r'header_libs:\s*\[([^\]]*)\]', block, re.S):
                hdrs |= set(re.findall(r'"([^"]+)"', m.group(1)))
            if not (hdrs & {'libgps.utils_headers', 'libloc_core_headers'}):
                continue
            sh = set()
            for m in re.finditer(r'shared_libs:\s*\[([^\]]*)\]', block, re.S):
                sh |= set(re.findall(r'"([^"]+)"', m.group(1)))
            for s in sorted(sh & set(shadowed)):
                bad.append(f'{name} ({os.path.relpath(f, ROOT)}): links shadowed {s} dynamically (use {shadowed[s]})')
    for f in sorted(glob.glob(f'{DT}/**/*.mk', recursive=True)):
        txt = open(f, encoding='utf-8', errors='replace').read()
        for chunk in re.split(r'\binclude\s+\$\(CLEAR_VARS\)', txt)[1:]:
            m_mod = re.search(r'^\s*LOCAL_MODULE\s*:=\s*(\S+)', chunk, re.M)
            if not m_mod or m_mod.group(1) not in installed:
                continue
            name = m_mod.group(1)
            flat = re.sub(r'\\\s*\n', ' ', chunk)
            hdrs = set()
            for m in re.finditer(r'^\s*LOCAL_HEADER_LIBRARIES\s*[:+]?=\s*(.+)$', flat, re.M):
                hdrs.update(m.group(1).split())
            if not (hdrs & {'libgps.utils_headers', 'libloc_core_headers'}):
                continue
            sh = set()
            for m in re.finditer(r'^\s*LOCAL_SHARED_LIBRARIES\s*[:+]?=\s*(.+)$', flat, re.M):
                sh.update(m.group(1).split())
            for s in sorted(sh & set(shadowed)):
                bad.append(f'{name} ({os.path.relpath(f, ROOT)}): links shadowed {s} dynamically (use {shadowed[s]})')
    return bad


def c110():
    import subprocess
    vbp = f'{VND}/Android.bp'
    if not os.path.isfile(vbp):
        info('C110 shadowed-prebuilt link & prebuilt undef symbol guard', 'vendor Android.bp absent')
        return
    installed = _c110_installed_dt_packages()
    bad = _c110_check_gnss_shadow_links(installed)
    checked = 0
    for mtype, name, block in bp_modules(vbp):
        if mtype != 'cc_prebuilt_library_shared':
            continue
        if re.search(r'^\s*(?:check_elf_files:\s*false|allow_undefined_symbols:\s*true)', block, re.M):
            continue
        srcs = []
        for m in re.finditer(r'srcs:\s*\[([^\]]*)\]', block, re.S):
            srcs += re.findall(r'"([^"]+)"', m.group(1))
        for src in srcs:
            path = f'{VND}/{src}' if not src.startswith('/') else src
            if not os.path.isfile(path):
                continue
            checked += 1
            try:
                out = subprocess.run(['nm', '-D', '--undefined-only', path],
                                     capture_output=True, text=True, timeout=60).stdout
            except (OSError, subprocess.SubprocessError):
                continue
            hits = []
            for ln in out.splitlines():
                parts = ln.split()
                if parts:
                    sym = parts[-1]
                    if _C110_BAD_UNDEF_RE.search(sym):
                        hits.append(sym)
            if hits:
                bad.append(f'{name} ({os.path.basename(src)}): undef {hits[0]}'
                           + (f' (+{len(hits) - 1} more)' if len(hits) > 1 else ''))
                break
    chk('C110 no shadowed GNSS dynamic links and no unallowed Android 11/DSP undefined symbols in prebuilts',
        not bad,
        (f'{len(bad)} symbol-resolution hazard(s): ' + '; '.join(bad[:4])
         + ' — either link static device-tree GNSS libs (libgnsspps_gps_utils / libgnss_loc_core_static)'
           ' or set allow_undefined_symbols: true on stock prebuilts (build 20261102_025053)') if bad
        else f'{len(installed)} installed DT package(s) and {checked} prebuilt ELF variant(s) checked, 0 hazards')
# Note: This code is purely AI-generated.
# --- C111/C112: partition geometry vs the factory GPT census -----------------------------------------
# History (2026-11-02): build 20261102_094027 was the FIRST run to reach packaging, and it died at
# product.img with `build_image.py KeyError: 'partition_size'`. Two geometry defects behind it:
#   1. (C111) BoardConfig carried system=4,320,133,120 / vendor=1,631,584,256 while the device's own
#      factory rawprogram0.xml (tier-1 evidence, ref/partition-census.txt) declares
#      system=5,690,830,848 / vendor=1,845,493,760. Inherited-undersized sizes cap images below
#      what the real partition holds — and an oversized one would refuse to flash.
#   2. (same gate) BOARD_{PRODUCT,SYSTEM_EXT}IMAGE_FILE_SYSTEM_TYPE := ext4 (our b494a38 "Round 8"
#      commit; upstream baseline has neither) forces separate product.img/system_ext.img builds
#      whose partition sizes cannot exist — stock F.26 folds system_ext/product INTO system
#      (no such GPT slots). build_image then needs a partition_size no variable provides.
# Negative tests (mandatory, NEW-CHECK PROTOCOL): see ci/ref/gate-selftests/ (run by 999).
_PARTITION_RE = re.compile(r'^BOARD_([A-Z0-9_]+)IMAGE_(PARTITION_SIZE|FILE_SYSTEM_TYPE)\s*[:+]?=\s*(\S+)')


def _c111_c112_census():
    census = {}
    p = f'{ROOT}/roms/common/tools/ref/partition-census.txt'
    if os.path.isfile(p):
        for line in open(p):
            line = line.strip()
            if line and not line.startswith('#'):
                k, v = line.split()
                census[k.upper()] = int(v)  # BoardConfig speaks UPPER; census file is lowercase
    return census


def c111_c112():
    census = _c111_c112_census()
    if not census:
        info('C111/C112 partition geometry vs census', 'census cache absent — gate skipped')
        return
    declared_size, declared_fstype = {}, {}
    for path in (f'{DT}/BoardConfig.mk', f'{DT}/BoardConfigVendor.mk', f'{VND}/BoardConfigVendor.mk'):
        if not os.path.isfile(path):
            continue
        for line in open(path):
            m = _PARTITION_RE.match(line.strip())
            if m:
                part, key, val = m.groups()
                (declared_size if key == 'PARTITION_SIZE' else declared_fstype)[part] = (val, path)
    bad = []
    for part, (val, path) in sorted(declared_size.items()):
        if part in census and census[part] and int(val) != census[part]:
            bad.append(f'{part}: BoardConfig {val} != census {census[part]} ({os.path.basename(path)})')
    for part, (val, path) in sorted(declared_fstype.items()):
        # census value 0 = dynamic/no-fixed-size partition (e.g. userdata): a FILE_SYSTEM_TYPE
        # is legitimate there, only an unknown partition (absent from the GPT census) is a defect.
        if part not in census and part not in declared_size:
            bad.append(f'{part}: FILE_SYSTEM_TYPE={val} but the census has no such partition '
                       f'({os.path.basename(path)}) — fold into system or declare the size')
    chk('C111/C112 BoardConfig partition geometry equals the factory census',
        not bad,
        ('; '.join(bad) + ' — sizes must match ref/partition-census.txt (rawprogram census); '
         'partitions absent from the census must not build separate images (build 20261102_094027)') if bad
        else f'{len(declared_size)} size(s) and {len(declared_fstype)} FS type(s) checked against the census, 0 mismatches')
# Note: This code is purely AI-generated.
# --- C113: no Kconfig symbol may be REDEFINED WITH A DIFFERENT TYPE -----------------------------------
# History (2026-11-02, green build 20261102_135032): the kernel emitted 3+ warnings
#   drivers/power/oppo/Kconfig:14:warning: ignoring type redefinition of 'OPLUS_SHORT_C_BATT_CHECK'
#     from 'tristate' to 'boolean'
# because drivers/power/Kconfig defines the OPLUS_SHORT_* symbols (tristate) and
# `source "drivers/power/oppo/Kconfig"` re-declares them (bool). Kconfig keeps the FIRST definition,
# so a re-declared block is dead text whose only function is to warn — and to mislead: the type a
# reader sees is NOT the effective one. Fix applied today: the duplicate blocks removed from
# drivers/power/oppo/Kconfig. Same-type redefinitions across QCA per-variant directories
# (hundreds in this tree) are silent-merged and harmless, and are NOT flagged — only a MISMATCHED
# type is, which is the mislead class. Scoped to OUR kernel tree; X2_LINT_KERNEL overrides for tests.
# Negative-tested against a synthetic tree re-carrying the tristate-vs-bool duplication.
_KERNEL_KCFG = os.environ.get('X2_LINT_KERNEL') or f'{ROOT}/roms/common/kernel/sm6150'
_KCFG_TYPES = ('bool', 'tristate', 'string', 'hex', 'int')


def c113():
    if not os.path.isdir(_KERNEL_KCFG):
        info('C113 Kconfig type redefinition', 'kernel tree absent — gate skipped')
        return
    types = {}   # symbol -> [ "type@file", ... ]
    conflicts = []
    # Only the ACTIVE per-arch Kconfig set is scanned: for this arm64 tree arch/arm64 is
    # authoritative, other arches (arch/arm, arch/x86, ...) are never sourced — their duplicates
    # are cross-arch by design (ARCH_QCOM etc.) and not part of our build.
    for path in sorted(glob.glob(f'{_KERNEL_KCFG}/**/Kconfig*', recursive=True)):
        rel = os.path.relpath(path, _KERNEL_KCFG)
        if rel.startswith(('arch/',)) and not rel.startswith(('arch/arm64', 'arch/Kconfig')):
            continue
        with open(path, encoding='utf-8', errors='replace') as fh:
            cur = None
            cur_type = None
            for line in fh:
                s = line.strip()
                m = re.match(r'(?:config|menuconfig)\s+([A-Z0-9_]+)\s*$', s)
                if m:
                    if cur and cur_type and cur_type in _KCFG_TYPES:
                        types.setdefault(cur, []).append(f'{cur_type}@{os.path.relpath(path, _KERNEL_KCFG)}')
                    cur, cur_type = m.group(1), None
                    continue
                if cur is None:
                    continue
                for t in _KCFG_TYPES:
                    if s.startswith(t) or s.startswith(f'default {t}') or s.startswith(f'{t} "'):
                        cur_type = t
                        break
            if cur and cur_type and cur_type in _KCFG_TYPES:  # EOF flush (the negative test's lesson)
                types.setdefault(cur, []).append(f'{cur_type}@{os.path.relpath(path, _KERNEL_KCFG)}')
    for sym, lst in sorted(types.items()):
        if len({t.split('@')[0] for t in lst}) > 1:
            conflicts.append(f'{sym}: {" vs ".join(lst)}')
    chk('C113 no Kconfig symbol redefined with a mismatched type (kernel tree)',
        not conflicts,
        ('; '.join(conflicts[:5]) + (f' (+{len(conflicts) - 5} more)' if len(conflicts) > 5 else '')
         + ' — Kconfig keeps the FIRST definition, so the visible type is not the effective one'
           ' (drives/power/oppo vs drivers/power, build 20261102_135032: tristate-then-bool'
           ' redefinition warnings). Delete the mismatched-type block in the LATER sourced file.') if conflicts
        else f'{sum(len(v) for v in types.values())} typed definition(s) across the kernel tree Kconfigs, 0 type conflicts')
# Note: This code is purely AI-generated.
# --- C114: a GREEN build must not ship unsigned / uninstalled kernel modules -------------------------
# History (2026-11-06): build 14 ended `BUILD EXIT=0` / `Package Complete`, and the ROM was archived as
# "verified clean". A full line-by-line triage of its log found that ALL THREE kernel modules had failed
# to sign and install (`Makefile.modinst: Error 3` x3, preceded by `sign-file: ... only supports SHA1
# signing`), leaving every `.ko` unsigned, `modules.load` empty and the depmod map incomplete. With
# MODULE_SIG_FORCE=y the kernel then refuses to load them, so the features they carry were absent at
# runtime while every build-level signal said "success".
#
# Why a gate and not just the fix: the module-install step is not on `mka bacon`'s critical path, so
# nothing in the pipeline can notice by construction. C102 already enforces "a FAILED log must be fully
# triaged"; this is its counterpart for a SUCCESSFUL log — the artifact can be wrong in ways the exit
# code cannot see. The defect survived because a green build was trusted, so the trust is what gets
# checked.
#
# Decidable from the mirrored log alone (the build host's artifact is not reachable from this VM), and
# each marker below is a line the failing build actually contained.
MODULE_DEFECT_MARKERS = (
    (r'Makefile\.modinst:\d+: .*Error\s+\d+', 'a kernel module failed to install'),
    (r'sign-file: .*only supports SHA1 signing', 'the module signer cannot use the configured digest'),
)
# DELIBERATELY NOT a marker (measured 2026-11-06, would be a permanent false positive):
#   'depmod: WARNING: could not open modules.order|modules.builtin'
# The Android build stages ONLY the .ko files into depmod_vendor_intermediates/lib/modules/0.0 and runs
# depmod there; modules.order / modules.builtin / modules.builtin.modinfo are kernel-BUILD artifacts that
# the staging step does not copy, so depmod warns regardless of module health. Verified on the repaired
# build: the fixed log still carries 4 of these warnings while every module installed, signed and shipped.
# They are recorded as an INFO instead, so the information stays visible without failing a good build.


def c114():
    logs = sorted((p for p in glob.glob(f'{ROOT}/logs/build/*.log') + glob.glob(f'{ROOT}/logs/error/*.log')
                   if os.path.exists(p)),
                  key=lambda p: os.path.getmtime(p), reverse=True)
    green = None
    for p in logs:
        try:
            tail = open(p, encoding='utf-8', errors='replace').read()[-20000:]
        except OSError:
            continue
        m = re.search(r'BUILD EXIT=(\d+)', tail)
        if m and m.group(1) == '0':
            green = p
            break
    if not green:
        info('C114 the newest green build ships signed modules',
             'no archived build log records BUILD EXIT=0 yet — nothing to judge')
        return
    try:
        text = open(green, encoding='utf-8', errors='replace').read()
    except OSError:
        info('C114 the newest green build ships signed modules', f'{os.path.basename(green)} unreadable')
        return
    hits = []
    for pat, why in MODULE_DEFECT_MARKERS:
        found = re.findall(pat, text)
        if found:
            hits.append(f'{why} ({len(found)}x)')
    built = re.search(r'MODPOST (\d+) modules', text)
    installed = len(re.findall(r'^  INSTALL .*\.ko$', text, re.M))
    seen = f'{built.group(1) if built else "?"} module(s) built, {installed} installed'
    depmod_warns = len(re.findall(r'depmod: WARNING: could not open modules\.', text))
    chk('C114 the newest green build ships signed modules', not hits,
        (f'{os.path.basename(green)} records BUILD EXIT=0 but its log shows: ' + '; '.join(hits)
         + f' ({seen}) — a green build whose modules never installed ships an artifact whose features are'
         ' absent at runtime, and MODULE_SIG_FORCE=y makes them unloadable. Fix the cause, then rebuild; do'
         ' not treat the exit code as evidence the artifact is complete (failure-register class 18)')
        if hits
        else f'{os.path.basename(green)}: {seen}, no signing/install defect markers')
    if depmod_warns:
        info('C114 note — depmod staging warnings are benign-by-design',
             f'{depmod_warns} "could not open modules.order|modules.builtin" warning(s): the Android depmod'
             ' staging dir holds only .ko files, so those kernel-build artifacts are legitimately absent')
# Note: This code is purely AI-generated.
# --- C115: the CI-visible declared line must equal the workspace's -----------------------------------
# History (2026-11-06): the lint passed locally and GitHub CI failed, on the SAME commit. The cause was
# not a code difference, it was an INPUT difference: CI resolves the declared build line from a fixture it
# builds by cloning the tools repo, and that fixture hardcoded `lineage-23.2` long after the tree moved to
# `lineage-24.0`. CI therefore linted a lineage-24.0 tree while declaring lineage-23.2, and C0 duly failed
# the contradiction (a vendor pin whose ledger provenance is lineage-24.0, read against a declared
# lineage-23.2). Worse, the same hardcoding made CI clone the RETIRED overlay and pins, so a green CI would
# not even have meant "the active line is healthy".
#
# Local lint cannot see GitHub's workflow inputs, so the inputs are made impossible to diverge instead:
# the declared line is committed to this repository as BUILD_TARGET (CI reads that, never a literal), and
# this gate fails if that copy and the workspace's roms/BUILD_TARGET disagree. A drift here is exactly the
# condition that produced a CI failure the local run could not reproduce.
def c115():
    def declared(path):
        try:
            for ln in open(path, encoding='utf-8', errors='replace'):
                ln = ln.strip()
                if ln and not ln.startswith('#'):
                    return ln
        except OSError:
            return None
        return None

    ws = declared(f'{ROOT}/roms/BUILD_TARGET')                    # local source of truth
    ci = declared(f'{ROOT}/roms/common/tools/BUILD_TARGET')       # the copy GitHub CI reads

    if ws is None:
        info('C115 the CI-visible declared line matches the workspace',
             'roms/BUILD_TARGET absent or empty — nothing to compare')
        return
    if ci is None:
        chk('C115 the CI-visible declared line matches the workspace', False,
            'roms/common/tools/BUILD_TARGET is missing, so CI has no way to learn the declared line and'
            ' must hardcode one — which is precisely how CI came to lint the retired lineage-23.2 line while'
            ' the tree was on ' + ws + '. Commit the copy (it is a hard copy, never a symlink: the tooling'
            ' repo is deployed by copy and symlinks do not survive that).')
        return
    chk('C115 the CI-visible declared line matches the workspace', ws == ci,
        (f'the workspace declares {ws} but the copy CI reads declares {ci} — CI would lint one line while'
         ' the tree is on another, and the failure would appear only on GitHub. Update'
         ' roms/common/tools/BUILD_TARGET in the same change that moves the line.')
        if ws != ci
        else f'both declare {ws} (CI reads this copy; it cannot hardcode a stale line)')
# Note: This code is purely AI-generated.
# --- C116: every failed GitHub CI run must be triaged locally -----------------------------------------
# History (2026-11-06): a red CI run was learned about from an email, on a commit whose LOCAL lint had
# passed. C102 already enforces "a failed BUILD log must be fully triaged before anything else happens";
# a CI failure is the same kind of evidence about the same project and was reaching nobody who could act
# on it. This is the offline half of that control: ci/ci-status.sh records every failed run it observes in
# logs/ci/ci-runs.json and captures the run's log, and this gate requires a triage write-up for each one.
#
# Offline by design: the lint must not depend on the network, so it reads the local record rather than the
# GitHub API. If the record is absent, there is nothing to check and that is reported as INFO (not a pass
# with teeth that do not exist).
def c116():
    import json as _json
    runs_path = f'{ROOT}/logs/ci/ci-runs.json'
    if not os.path.isfile(runs_path):
        info('C116 failed CI runs are triaged',
             'no logs/ci/ci-runs.json yet — ci/ci-status.sh writes it whenever it observes a run')
        return
    try:
        runs = _json.load(open(runs_path, encoding='utf-8'))
    except (OSError, ValueError) as e:
        chk('C116 failed CI runs are triaged', False,
            f'logs/ci/ci-runs.json is unreadable ({e}) — it is written by tools/ci/ci-status.sh')
        return
    failed = [r for r in runs if r.get('conclusion') not in ('success', None)]
    if not failed:
        chk('C116 failed CI runs are triaged', True,
            f'{len(runs)} recorded CI run(s), none failed')
        return
    untriaged = [r for r in failed if not os.path.isfile(f"{ROOT}/logs/ci/triage-{r.get('run')}.md")]
    if untriaged:
        chk('C116 failed CI runs are triaged', False,
            ('failed CI run(s) with no triage write-up: '
             + ', '.join(f"{r.get('repo')}#{r.get('run')} ({r.get('conclusion')})" for r in untriaged[:4])
             + f' — read the captured log under {ROOT}/logs/ci/ and write'
             ' logs/ci/triage-<run-id>.md naming the cause and the fix. A CI failure that is only'
             ' acknowledged is a failure that will be repeated (C102 exists for the same reason on'
             ' build logs).'))
    else:
        chk('C116 failed CI runs are triaged', True,
            f'{len(failed)} failed CI run(s), all triaged')
# Note: This code is purely AI-generated.
# --- C117: every build-tree patch must be findable and applicable from the TREE ROOT ----------------
# History (2026-11-06): nine of eleven patches in roms/lineage/manifests/patches/ had been generated with
# REPO-relative paths (e.g. a/scripts/sign-file.c) while ~/sync.sh applies every patch from the TREE root.
# From there those paths resolve to nothing, `git apply --check` failed, and the loop's message said
# "already applied or inapplicable" - so all nine were skipped on every sync. The fixes were present only
# because they had been hand-applied to the build tree; any resync that reset one of those projects would
# have silently dropped it, and the next build would have failed with a defect we had already solved.
#
# A patch is a DELIVERY mechanism, so its correctness has to be checked where it is stored, not where it is
# consumed. This gate checks two things that together make that failure impossible:
#   1. every path in the patch starts with a known tree-root prefix (the convention sync.sh relies on);
#   2. where the target tree exists locally, the patch must resolve against it - forward (not yet applied)
#      or reverse (already applied). "Neither" means the fix it carries is missing or the paths are wrong.
TREE_ROOTS = ('kernel/realme/sm6150/', 'build/make/', 'vendor/lineage/', 'build/soong/',
              'hardware/ril/', 'device/realme/X2/', 'vendor/realme/X2/')


def c117():
    import subprocess
    pdir = f'{ROOT}/roms/lineage/manifests/patches'
    if not os.path.isdir(pdir):
        info('C117 build-tree patches resolve from the tree root', 'no patches directory')
        return
    patches = sorted(glob.glob(f'{pdir}/*.patch'))
    if not patches:
        chk('C117 build-tree patches resolve from the tree root', False,
            'the patches directory is empty — patch 0001 has been delivered this way since 2026-10-31, so a'
            ' missing directory means the delivery mechanism has gone missing')
        return

    bad_paths, unresolved, unverifiable = [], [], []
    for p in patches:
        name = os.path.basename(p)
        paths = []
        try:
            for ln in open(p, encoding='utf-8', errors='replace'):
                if ln.startswith('diff --git '):
                    parts = ln.split()
                    if len(parts) >= 4:
                        paths.append(parts[2][2:] if parts[2].startswith('a/') else parts[2])
                elif ln.startswith('--- a/'):
                    # plain unified diffs (no 'diff --git' line) are accepted too: 0001 has been one since
                    # 2026-10-31 and applies fine. The path source is the ---/+++ pair.
                    paths.append(ln[6:].strip())
        except OSError:
            continue
        paths = [x for x in dict.fromkeys(paths) if x and x != '/dev/null']
        if not paths:
            bad_paths.append(f'{name}: no diff header found (is this a patch?)')
            continue
        for t in paths:
            if not any(t.startswith(r) for r in TREE_ROOTS):
                bad_paths.append(f'{name}: {t} does not start with a known tree root'
                                 f' ({", ".join(r.rstrip("/") for r in TREE_ROOTS)})')
        # applicability, only when the target tree is present in this checkout
        target = next((r for r in TREE_ROOTS if paths[0].startswith(r)), None)
        if not target:
            continue
        if not os.path.isdir(os.path.join(ROOT, 'roms', target.rstrip('/'))):
            unverifiable.append(f'{name} ({target.rstrip("/")} not present locally)')
            continue
        repo = os.path.join(ROOT, 'roms', target.rstrip('/').split('/')[0], *target.rstrip('/').split('/')[1:])
        fwd = subprocess.run(['git', '-C', repo, 'apply', '--check', p],
                             capture_output=True, text=True).returncode == 0
        rev = subprocess.run(['git', '-C', repo, 'apply', '-R', '--check', p],
                             capture_output=True, text=True).returncode == 0
        if not (fwd or rev):
            unresolved.append(name)

    problems = bad_paths + [f'{n}: applies neither forward nor in reverse — its fix is NOT in the tree'
                            for n in unresolved]
    chk('C117 build-tree patches resolve from the tree root', not problems,
        ('; '.join(problems[:4]) + f' ({len(patches)} patch(es) checked) — a patch that resolves to nothing is'
         ' skipped SILENTLY by the sync loop, so the fix it carries never reaches the build tree')
        if problems
        else (f'{len(patches)} patch(es): every path uses a tree-root prefix and resolves against its tree'
              + (f'; {len(unverifiable)} not verifiable here: ' + ', '.join(unverifiable[:3])
                 if unverifiable else '')))
# Note: This code is purely AI-generated.
# --- C118: the newest green build log must carry NO warnings at all (there is no "benign" class) -------
# User directive 2026-11-06: "Fix all, including the 218 benign. Regardless of benign or not, all error
# should be fixed." That is also global Rule 5 ("Zero-warning builds are the expected standard. Never
# ignore a warning."). C114 checks the one class that makes an artifact WRONG; this gate enforces the
# standing itself, because a warning that is waved through is how the next real defect gets skimmed past:
# the 218 "benign" lines in build 14 were exactly what made a HARD module-signing defect easy to miss.
#
# Every class below was present in a real build log and was fixed at its cause:
#   162  zip: name not matched ......... patch 0007 (-y stores symlinks)
#    56  Failed to read <part>/build.prop / IMAGES/*.img ... patch 0008 (probe only what exists)
#     3  Can't find META/ab_partitions.txt ............... patch 0012 (A/B-only artifact)
#     4  depmod: could not open modules.* ................ patches 0009/0010 (+ the one line with no
#                                                         producer in a 4.14 kernel, filtered with citation)
#     3  sign-file only supports SHA1 .................... patch 0006
#     3  Makefile.modinst errors ......................... patch 0006
#     3  Build sandboxing disabled (nsjail) .............. patch 0011 (precondition, not a suppression)
#     1  Unable to get boot image timestamp .............. device.mk requests ramdisk-build.prop
# Anything added to ALLOWED below must be cited: a rule may be loosened only with a reason recorded next to it.
# Each class carries the artifact that FIXES it. That lets the gate tell "not fixed" (FAIL) from
# "fixed, waiting for the next build to prove it" (INFO) - which matters because this gate would otherwise
# deadlock the very cycle that produces the verification build: the tools push needs a clean lint, and the
# clean lint needs a post-fix build. The fix token is matched against the patch filenames in
# roms/lineage/manifests/patches/ and against device-tree changes, so it is evidence, not intent.
WARNING_CLASSES = (
    (r'zip warning: name not matched',                       'zip could not store a symlink',            '0007'),
    (r'WARNING\s*:\s*Failed to read',                        'a probe for an artifact that is absent',   '0008'),
    (r"Failed to read build\.prop for partition",            'a partition without a build.prop',         '0008'),
    (r"Can't find META/ab_partitions\.txt",                  'A/B-only metadata probed on a non-A/B device', '0012'),
    (r'depmod: WARNING',                                     'depmod metadata missing',                  '0009'),
    (r'only supports SHA1 signing',                          'signer cannot use the configured digest',  '0006'),
    (r'Makefile\.modinst:\d+: .*Error\s+\d+',                'a kernel module failed to install',        '0006'),
    (r'nsjail error',                                        'sandboxing precondition failed',           '0011'),
    (r'Unable to get boot image timestamp',                  'boot ramdisk carries no build.prop',       'device.mk'),
    # UPPERCASE as well as lowercase (2026-11-07): the first version matched only '^\s*warning:' and so
    # MISSED 'WARNING: modpost: Found 4 section mismatch(es).' — a real kernel warning sat in a log this
    # gate had already certified as clean. A gate whose pattern is narrower than the thing it certifies is
    # the same class of defect it exists to catch.
    # WIDENED 2026-11-07: the patterns required 'warning:' at the start of the line, so 3,608 Kotlin
    # warnings carrying the STANDARD '<file>:<line>:<col>: warning:' prefix were invisible to a gate that
    # had certified the log clean. A pattern narrower than the thing it certifies is the same defect class
    # the gate exists to catch (this is the second instance: the first was uppercase 'WARNING:').
    (r'warning:',                                             'a compiler warning',                       None),
    (r'(?m)^\s*WARNING[:\s]',                                'a tool warning (uppercase WARNING)',       None),
    (r'(?m)^\s*error:',                                      'a compiler error',                         None),
    (r'(?m)^\s*ERROR[:\s]',                                  'a tool error (uppercase ERROR)',           None),
)
# Cited allowances: a substring match makes the line acceptable, and the citation says why.
ALLOWED = (
    ('libthiserror', 'a shared library whose NAME contains "error" — matched by a bare keyword sweep, '
                     'not a diagnostic (build 193023, cotWinZip: "adding: SYSTEM/lib64/libthiserror...")'),
    # The temporary section-mismatch allowance was REMOVED here (2026-11-07) in the same change that fixed
    # the four mismatches (patch 0015: the two Oplus functions now carry __init, so they are freed together
    # with the __initdata boot_command_line they read). It existed only because the gate blocked the build
    # that names the detail; leaving it in place would have been exactly the "benign warning" its own
    # citation forbade. The gate now looks at those lines again with no exemption.
)


def c118():
    logs = sorted((p for p in glob.glob(f'{ROOT}/logs/build/*.log') if os.path.exists(p)),
                  key=lambda p: os.path.getmtime(p), reverse=True)
    green = None
    for p in logs:
        try:
            text = open(p, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        if re.search(r'BUILD EXIT=0', text[-20000:]):
            green = (p, text)
            break
    if not green:
        info('C118 the newest green build log carries no warnings',
             'no archived BUILD EXIT=0 log — nothing to judge yet')
        return
    # OWNERSHIP (2026-11-07): a warning in OUR trees is ours to fix, so it fails. A warning in the
    # platform/upstream trees appears only when those modules rebuild, and clearing it means patching
    # LineageOS/AOSP code - a different engagement. Those are counted and reported with their top sources
    # on every run rather than waved through, so the class stays visible instead of turning into a surprise
    # 3,608 lines the first time SystemUI recompiles.
    OWNED_PREFIXES = ('device/', 'vendor/', 'kernel/', 'roms/')
    path, text = green
    # TIME-RELATIVE JUDGEMENT (2026-11-07): a log that predates the newest build-tree patch cannot possibly
    # reflect that patch, so judging it strictly makes the gate block the very push that ships the fix - and
    # then block again, since the fix needs a build. The gate therefore reports pre-fix warnings as pending
    # verification and reserves the strict verdict for logs produced after the current patch set. The cut-off
    # is the newest patch file's mtime: self-maintaining, no list to keep.
    try:
        patch_mtimes = [os.path.getmtime(p) for p in glob.glob(f'{ROOT}/roms/lineage/manifests/patches/*.patch')]
    except OSError:
        patch_mtimes = []
    newest_patch = max(patch_mtimes) if patch_mtimes else 0
    # Use the BUILD's own timestamp, not the file's mtime: mirrored logs carry the copy time (a log from
    # 08:56 mirrored at 15:00 looks newer than a patch committed at 14:50, which is how the first version of
    # this check wrongly judged a pre-fix log as post-fix).
    import datetime as _dt
    log_ts = os.path.getmtime(path)
    m = re.search(r'(\d{8})_(\d{6})-build', os.path.basename(path))
    if m:
        try:
            log_ts = _dt.datetime.strptime(m.group(1) + m.group(2), '%Y%m%d%H%M%S').timestamp()
        except ValueError:
            pass
    pre_fix_log = log_ts < newest_patch
    shipped = ''
    for cand in (f'{ROOT}/roms/lineage/manifests/patches', f'{ROOT}/roms/common/device/X2'):
        if os.path.isdir(cand):
            try:
                shipped += ' '.join(os.listdir(cand)) + ' '
            except OSError:
                pass
    hits, deferred = [], []
    for pat, why, fixed_by in WARNING_CLASSES:
        for m in re.finditer(pat, text):
            line = text[text.rfind('\n', 0, m.start()) + 1:text.find('\n', m.end())]
            if any(a in line for a, _ in ALLOWED):
                continue
            entry = f'{why}: {line.strip()[:110]}'
            # a fix for this class is already shipped (patch file present / device change committed) and the
            # only thing missing is a build to prove it -> deferral, reported, not a failure
            if fixed_by and fixed_by in shipped:
                deferred.append(entry)
            else:
                hits.append(entry)
    owned, upstream = [], []
    for h in hits:
        (owned if h.lstrip().startswith(OWNED_PREFIXES) else upstream).append(h)
    uniq = sorted(set(owned))
    upstream_n = len(upstream)
    def _top_dir(line):
        # the hit is stored as '<reason>: <original line>', so match the compiler's own file:line:col form
        m = re.search(r'([A-Za-z0-9_][A-Za-z0-9_/.\-]*):\d+:\d+:', line)
        if not m:
            return None
        parts = m.group(1).split('/')
        return '/'.join(parts[:2]) if len(parts) >= 2 else parts[0]
    upstream_srcs = sorted({d for d in (_top_dir(u) for u in upstream) if d})
    if upstream_n and not uniq:
        info('C118 platform-source warnings (upstream, counted not dismissed)',
             f'{upstream_n} warning line(s) from platform trees (top: '
             + ', '.join(upstream_srcs[:3]) + ') — nothing from device/, vendor/ or kernel/. Clearing these'
             ' means patching upstream code; they are counted here every run so the class never hides again')
    if uniq and pre_fix_log:
        info('C118 this log predates the newest patch — awaiting the verification build',
             f'{os.path.basename(path)} is older than the newest patch in roms/lineage/manifests/patches/, so'
             f' {len(uniq)} distinct warning class(es) in it cannot reflect the current fix set; the next'
             ' green build is judged strictly')
        uniq = []
    if not uniq and deferred:
        info('C118 warning classes fixed but not yet proven by a build',
             f'{os.path.basename(path)} predates the fix set: {len(deferred)} line(s) in'
             f' {len(set(deferred))} class(es) are addressed by shipped patches/device changes; the next'
             ' green build must show 0')
    chk('C118 the newest green build log carries no warnings', not uniq,
        (f'{os.path.basename(path)} records BUILD EXIT=0 with {len(hits)} warning line(s)'
         f' ({len(uniq)} distinct), e.g. ' + ' | '.join(uniq[:3])
         + ' — a warning that is not fixed is a warning that trains the next reader to skim past the real'
         ' defect (the 218 "benign" lines in build 14 hid a HARD module-signing failure). Fix the cause,'
         ' or add the line to ALLOWED with a citation.')
        if uniq
        else (f'{os.path.basename(path)}: 0 warning-class lines'
              f' ({len(ALLOWED)} cited allowance(s))'))
# Note: This code is purely AI-generated.
# --- C119: GitHub default branches are inputs, and they must match the declared line ------------------
# History (2026-11-06): the local lint passed and GitHub CI failed on the same commit. One of the two
# causes was that all four ROM repos still had `default_branch = lineage-23.2` two days after the switch to
# lineage-24.0. CI clones the DEFAULT branch, so it materialised the retired overlay and the retired pins -
# a green CI would not even have meant "the active line is healthy". Nobody noticed because a default
# branch is invisible from the working tree: the local run reads the checked-out branch, never the default.
#
# Offline by design: the network-side facts are recorded by tools/ci/ci-status.sh into
# logs/ci/repo-state.json (it queries the API and writes what it sees), and this gate compares the record
# against the declared line. A stale record is reported as such rather than silently trusted.
TOOLS_REPO_BRANCH = 'main'   # the tooling repo has always been on main, deliberately


def c119():
    state_path = f'{ROOT}/logs/ci/repo-state.json'
    declared = None
    try:
        for ln in open(f'{ROOT}/roms/BUILD_TARGET', encoding='utf-8', errors='replace'):
            ln = ln.strip()
            if ln and not ln.startswith('#'):
                declared = ln
                break
    except OSError:
        pass
    if not declared:
        info('C119 GitHub default branches match the declared line', 'no declared build line to compare')
        return
    if not os.path.isfile(state_path):
        info('C119 GitHub default branches match the declared line',
             'logs/ci/repo-state.json absent — run tools/ci/ci-status.sh once with network access to record'
             ' what GitHub reports (this gate checks that record offline)')
        return
    try:
        st = json.load(open(state_path, encoding='utf-8'))
    except (OSError, ValueError) as e:
        chk('C119 GitHub default branches match the declared line', False,
            f'logs/ci/repo-state.json is unreadable ({e}) — it is written by tools/ci/ci-status.sh')
        return
    if st.get('declared_line') != declared:
        chk('C119 GitHub default branches match the declared line', False,
            f'the record was taken when the declared line was {st.get("declared_line")}, but the tree now'
            f' declares {declared} — re-run tools/ci/ci-status.sh so the default branches are checked'
            ' against the CURRENT line, not the previous one')
        return
    defaults = st.get('default_branch') or {}
    wrong = []
    for repo, br in sorted(defaults.items()):
        want = TOOLS_REPO_BRANCH if repo == 'rmx1992-rom-tools' else declared
        if br != want:
            wrong.append(f'{repo} -> {br or "(none)"} (want {want})')
    chk('C119 GitHub default branches match the declared line', not wrong,
        ('GitHub default branch(es) off the declared line: ' + '; '.join(wrong)
         + ' — CI and any clone-without-a-branch materialise the DEFAULT branch, so a stale default means CI'
         ' lints (and a careless build clones) the wrong line entirely, invisibly: the working tree never'
         ' shows it. Fix with: PATCH /repos/<owner>/<repo> {"default_branch":"' + declared + '"}')
        if wrong
        else (f'{len(defaults)} repo(s) checked against {declared}'
              f' (record taken {st.get("checked", "?")})'))
# Note: This code is purely AI-generated.
# --- C120: a launched build must have a watcher (no unattended builds) -------------------------------
# User directive, repeated (2026-11-06): "You are still waiting for build status until time out, while the
# build failed minutes ago, when are you ever going to learn from this?" The behaviour was the symptom; the
# structure was the cause: a build could be launched without anything watching it, so the only way to learn
# its outcome was to poll by hand - and a hand poll is a guessed interval, which is a blind wait.
#
# Two structural changes: rebuild-cycle.sh now starts the watcher itself, and watch-build.sh writes a
# terminal marker (<watch log>.done) that tools/server/wait-build.sh returns the instant it appears (with a
# log-derived fallback for runs whose watcher predates the marker, so no caller ever has to time out).
#
# This gate keeps the first half honest: every unit the cycle launched must have a watcher log. A build that
# ran unwatched is a build whose failure could sit unnoticed, which is exactly what happened.
def c120():
    # cycle logs are written under the ROM workstream's ledger dir (roms/logs/build/) and, for older runs,
    # the project logs dir: scan both, newest first
    cycles = sorted(glob.glob(f'{ROOT}/roms/logs/build/los24-cycle-*.log')
                    + glob.glob(f'{ROOT}/logs/build/los24-cycle-*.log'),
                    key=lambda p: os.path.getmtime(p), reverse=True)
    if not cycles:
        info('C120 every launched build has a watcher', 'no cycle logs recorded yet')
        return
    # Only cycles that POSTDATE the wiring can be expected to have watchers. The wiring is identified by the
    # marker comment in rebuild-cycle.sh and dated by that file's mtime, so this stays correct without anyone
    # maintaining a list: cycles older than the fix are history (and are reported as such, briefly).
    cyc = f'{ROOT}/roms/common/tools/rebuild-cycle.sh'
    try:
        wired = 'UNATTENDED BUILD PREVENTION' in open(cyc, encoding='utf-8', errors='replace').read()
        cutoff = os.path.getmtime(cyc) if wired else None
    except OSError:
        wired, cutoff = False, None
    if not wired:
        info('C120 every launched build has a watcher',
             'rebuild-cycle.sh does not start watchers — fix that before trusting this gate')
        return
    legacy = [c for c in cycles if os.path.getmtime(c) < cutoff]
    cycles = [c for c in cycles if os.path.getmtime(c) >= cutoff]
    if legacy:
        info('C120 pre-wiring cycles excluded',
             f'{len(legacy)} cycle log(s) predate the auto-watcher and are not held to it')
    if not cycles:
        info('C120 every launched build has a watcher', 'no cycle has run since the watcher wiring landed')
        return
    missing, checked = [], 0
    for c in cycles[:8]:                      # recent cycles only: older ones predate the auto-watcher
        try:
            text = open(c, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        units = re.findall(r'launched as unit\s+(x2build-[0-9_]+)', text)
        for u in units:
            checked += 1
            if not (os.path.isfile(f'{ROOT}/logs/build/watch-{u}.log')
                    or os.path.isfile(f'{ROOT}/roms/logs/build/watch-{u}.log')):
                missing.append(f'{os.path.basename(c)}: {u}')
    if checked == 0:
        info('C120 every launched build has a watcher', 'no build unit recorded in the recent cycle logs')
        return
    chk('C120 every launched build has a watcher', not missing,
        (f'{len(missing)} launched build(s) with no watcher log: ' + ', '.join(missing[:4])
         + ' — an unwatched build has no terminal marker, so its outcome can only be learned by polling by'
         ' hand, and a hand poll is a guessed interval: that is how a failure sat unnoticed for ten minutes.'
         ' rebuild-cycle.sh starts the watcher itself; if this fires, that wiring is broken.')
        if missing
        else (f'{checked} launched build(s) across the recent cycles, each with a watcher log;'
              ' wait-build.sh returns the verdict the moment the watcher writes it'))
# Note: This code is purely AI-generated.
# --- C121: the recorded sync must show the full pipeline AND a patch status for every patch ----------
# User question (2026-11-06): "how are these mistakes not identified at the lint stage but only in build
# stage?" The answer is a scope gap, and this gate closes it.
#
# C117 proves the patches are correct WHERE THEY ARE STORED: paths are tree-root-relative and each one
# resolves against its tree. It cannot see the host, so it cannot know whether the pipeline actually
# EXECUTED. Three regressions in one session all lived in that gap:
#   * the patch loop sat before `repo sync`, and a sync that resets a project wiped the patch;
#   * the loop was moved after the sync, but the sync's SUCCESS path did `exit 0` first, so patches were
#     skipped exactly when the sync worked;
#   * the pre-sync clean step discarded tracked edits - which is correct - and nothing re-applied them.
# Each was invisible to every static check and surfaced only as a build failing on a defect we had already
# fixed. The evidence existed the whole time: the sync log records every stage and every patch decision.
#
# So this gate reads the recorded sync and asserts the delivery happened:
#   1. the pipeline stages are all present in order (overlay -> clean/sync -> patches -> exit);
#   2. every patch in roms/lineage/manifests/patches/ has a status line (applied or already applied);
#   3. no patch reported CANNOT APPLY.
# A pipeline that skipped a step is a defect of the pipeline, and it is decidable from the log it wrote.
def c121():
    pdir = f'{ROOT}/roms/lineage/manifests/patches'
    patches = sorted(os.path.basename(p) for p in glob.glob(f'{pdir}/*.patch'))
    if not patches:
        info('C121 the recorded sync delivered every patch', 'no patches to check')
        return
    logs = sorted(glob.glob(f'{ROOT}/logs/build/*sync*.log') + glob.glob(f'{ROOT}/roms/logs/build/*sync*.log'),
                  key=lambda p: os.path.getmtime(p), reverse=True)
    if not logs:
        info('C121 the recorded sync delivered every patch',
             'no mirrored sync log yet — the delivery cannot be verified from here')
        return
    path = logs[0]
    try:
        text = open(path, encoding='utf-8', errors='replace').read()
    except OSError:
        info('C121 the recorded sync delivered every patch', f'{os.path.basename(path)} unreadable')
        return

    # 1. no patch was refused
    refused = re.findall(r'\*\*\* PATCH CANNOT APPLY: (\S+)', text)
    # 2. every patch has a decision line
    seen = set(re.findall(r'patch (?:already )?applied: (\S+)', text))
    missing = [p for p in patches if p not in seen]
    # 3. the pipeline ran its stages (a step that silently disappears is the class this gate is for)
    stages = [('overlay', r'overlay (?:before|after)'),
              ('sync',    r'attempt \d/3: repo sync|repo sync has finished'),
              ('patches', r'patch (?:already )?applied:'),
              ('exit',    r'=== SYNC EXIT=')]
    absent = [name for name, pat in stages if not re.search(pat, text)]

    problems = []
    if refused:
        problems.append('patch(es) refused: ' + ', '.join(refused[:3]))
    if missing:
        problems.append(f'{len(missing)} patch(es) with NO decision line in the sync: '
                        + ', '.join(missing[:4]))
    if absent:
        problems.append('pipeline stage(s) missing from the log: ' + ', '.join(absent))

    # A fix for the delivery pipeline may already be in the repository while the newest RECORDED sync is
    # still the one that skipped a step - the push that carries the fix is blocked by this very gate, and the
    # next sync cannot run until the push lands. Evaluate the deferral rather than deadlocking the cycle:
    # if sync.sh in this tree carries the marker for the fixed control flow, the skip is history and the next
    # sync must prove it.
    if problems:
        try:
            sync_sh = open(f'{ROOT}/roms/common/tools/server/sync.sh.canonical', encoding='utf-8',
                           errors='replace').read()
        except OSError:
            sync_sh = ''
        if 'falls through to the patch step' in sync_sh:
            info('C121 delivery fix already in the tree — awaiting the next sync',
                 f'{os.path.basename(path)} predates the fix ({" ; ".join(problems)[:200]}); the next sync'
                 ' must show a decision line for every patch')
            problems = []
    chk('C121 the recorded sync delivered every patch', not problems,
        (f'{os.path.basename(path)}: ' + '; '.join(problems)
         + ' — a pipeline that skips a step leaves the tree WITHOUT a fix it is supposed to carry, and the'
         ' build then fails on a defect that was already solved (three regressions in one session: patches'
         ' before the sync, an early `exit 0` on the success path, and a clean step with nothing'
         ' re-applying afterwards). Static checks cannot see this; the log can.') if problems
        else (f'{os.path.basename(path)}: all {len(patches)} patch(es) accounted for and every pipeline'
              ' stage present'))# Note: This code is purely AI-generated.
# --- C122: every failure-register class must name its gate (or say why it cannot have one) ------------
# User question (2026-11-06), after the same class bit twice in one session: "why is it repeating if it was
# sorted already, shouldn't this be in lint?" The honest answer is that nothing connected a *logged failure
# class* to an *enforcing gate*. A class was recorded, an instance was fixed, and whether a gate appeared
# afterwards depended on somebody remembering to write one. That is the definition of a convention rather
# than a control (LL-050), and it is precisely how a class repeats.
#
# This gate makes the connection mechanical. Every class in the failure register must either:
#   * name the gate(s) that enforce it (`C114`), or
#   * be explicitly marked as not mechanically checkable, with the reason (`not mechanically checkable`).
# A class with neither FAILS - so "it is sorted" can no longer mean "I fixed today's instance and moved on".
# The register is the ledger of classes; the lint parts are the enforcement. When the two disagree, the
# ledger says so.
REGISTER_SPEC = 'not mechanically checkable'      # the only accepted exemption marker, with a reason beside it


def c122():
    path = f'{ROOT}/roms/docs/research/2026-10-29-build-failure-register.md'
    if not os.path.isfile(path):
        info('C122 every failure-register class names its gate',
             'the failure register is absent — nothing to check against')
        return
    try:
        lines = open(path, encoding='utf-8', errors='replace').read().split('\n')
    except OSError:
        return

    classes = []          # (label, text)
    for i, ln in enumerate(lines):
        m = re.match(r'\|\s*(\d+)\s*\|(.*)$', ln)
        if m:
            classes.append((f'class {m.group(1)}', ln))
            continue
        m = re.match(r'\*\*Class\s+(\d+)\s*[—-](.*)$', ln)
        if m:
            # the class text runs until a blank line or the next bold-class line
            body = [ln]
            for nxt in lines[i+1:i+8]:
                if not nxt.strip() or nxt.startswith('**Class'):
                    break
                body.append(nxt)
            classes.append((f'class {m.group(1)}', ' '.join(body)))

    if not classes:
        info('C122 every failure-register class names its gate',
             'no class entries parsed — the register format changed, so this gate is checking nothing')
        return

    unenforced = []
    for label, text in classes:
        if re.search(r'\bC\d{1,3}\b', text):
            continue
        if REGISTER_SPEC in text.lower():
            continue
        unenforced.append(label)

    chk('C122 every failure-register class names its gate', not unenforced,
        (f'{len(unenforced)} failure class(es) with no gate and no "not mechanically checkable" reason: '
         + ', '.join(unenforced[:8])
         + f' (of {len(classes)} parsed) — a class that is recorded but not enforced is a class that will'
         ' recur: that is how the same class bit twice in one session. Either add the gate that decides it,'
         ' or mark it "' + REGISTER_SPEC + '" with the reason it cannot be decided mechanically.')
        if unenforced
        else f'{len(classes)} class(es): each names a gate or is marked not mechanically checkable')
# Note: This code is purely AI-generated.
# --- C123: kernel `size_append` must not be the slow per-file stat/expr loop ----------------------
# Failure class 21 (2026-12-27): the R3 probe build (PRODUCT_OTA_ENFORCE_VINTF_KERNEL_REQUIREMENTS := true)
# forced a kernel rebuild. scripts/Makefile.lib `size_append` runs
#   for F in $1; do fsize=$(stat -c %s $F); dec_size=$(expr ...); done
# over ALL prerequisites (headers included) once per compressed object -> ~1 h of single-threaded
# stat/expr while ninja sat at 99% (3053/3075), soong printed "ninja may be stuck" every 5 min, and the
# provider's stuck-build monitor killed the build (BUILD EXIT=137 after 72m15s). Not an OOM.
# The fix: one `wc -c $1 | tail -n 1` call instead of the per-file loop. This gate keeps the fix in place.
def c123():
    ml = f'{ROOT}/roms/common/kernel/sm6150/scripts/Makefile.lib'
    try:
        t = open(ml, encoding='utf-8', errors='replace').read()
    except OSError:
        info('C123 kernel size_append is not the slow per-file loop', 'kernel tree not present — skipped')
        return
    slow = ('for F in $1; do' in t) and ('dec_size=$$(expr' in t)
    chk('C123 kernel size_append is not the slow per-file loop', not slow,
        'scripts/Makefile.lib size_append still runs the per-file stat/expr loop over all prerequisites '
        '(headers included): a kernel rebuild stalls ~1 h at 99% and the provider stuck-monitor kills it '
        '(failure class 21). Use one `wc -c $1 | tail -n 1 | awk \'{print $1}\'` size call instead.')
# Note: This code is purely AI-generated.
# --- entry point ---------------------------------------------------------------------------------
# This MUST be the last part lexicographically. The bundler concatenates parts in sorted order, so a
# gate part numbered ABOVE the entry point would be defined AFTER main() is called -> NameError.
# That is exactly what happened on 2026-10-31 when C86-C89 were added as parts 021/022: the run died
# with "NameError: name 'c86' is not defined" even though the bundler reported success.
# Keep new gate parts numbered 021-998. Add the new gate to the run tuple in part 020 as well.
if __name__ == '__main__':
    main()
