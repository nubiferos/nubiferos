#!/bin/bash
# NubiferOS automated boot-test marker emitter.
#
# Runs only in the live installer environment (boot=live) and writes
# progress markers to the serial port so a QEMU harness (testing/
# test-iso-boot.sh) can assert the ISO boots to a working installer.
# On real hardware without a serial port every write is a silent no-op,
# and on installed systems the boot=live guard exits immediately.
#
# The only hard assertion is a running Calamares process. graphical.target
# is reported when seen but is NOT a gate: in the kiosk/autologin live
# session the target can stay inactive even though the GUI is up.

grep -q 'boot=live' /proc/cmdline || exit 0

SERIAL="/dev/ttyS0"

emit() {
    echo "NUBIFER-BOOT-TEST: $1" > "$SERIAL" 2>/dev/null || true
}

emit "service-started"

# TPM diagnostic: report whether pre-launch detection flipped to LUKS2.
# (Informational — only meaningful when the test VM provides a TPM, e.g.
# QEMU + swtpm; absent on plain QEMU and that is expected.)
if [ -f /tmp/nubiferos-tpm-detected ]; then
    emit "tpm-detected (LUKS2 + auto-unlock path active)"
elif [ -c /dev/tpmrm0 ]; then
    emit "WARN tpm-present-but-not-detected"
fi

graphical_emitted=""
# Poll up to 480s (240 x 2s) for the installer
for _ in $(seq 1 240); do
    if [ -z "$graphical_emitted" ] && systemctl is-active graphical.target > /dev/null 2>&1; then
        emit "graphical-target"
        graphical_emitted=1
    fi
    if pgrep -x calamares > /dev/null 2>&1; then
        # A visible installer implies the GUI is up regardless of target state
        if [ -z "$graphical_emitted" ]; then
            emit "graphical-target"
        fi
        emit "calamares-running"

        # From here we also report what the INSTALL does, not just that the
        # installer appeared. The boot test's question is "does Calamares
        # start"; 0.1.7 answered yes and was still un-installable, because a
        # grub-pc conflict killed the packages module minutes later. Starting
        # is not installing, and nothing watched the difference.
        #
        # These markers let testing/test-iso-install.sh wait on evidence
        # instead of a stopwatch. A timeout reports install-outcome-unknown,
        # never silence — silence is indistinguishable from success.
        # WHERE CALAMARES ACTUALLY LOGS. .xinitrc runs `sudo calamares -d`, so
        # Calamares runs as ROOT and its session log lands under /root, not
        # under the installer user. Grepping the installer's path found an
        # empty nothing every time, which looks identical to "no install
        # events yet" — so the install markers never fired and the harness
        # waited out its timeout on a healthy install.
        #
        # The giveaway was already in this script's own diagnostics dump:
        # "--- calamares session log (tail) ---" with no lines under it.
        #
        # Resolved on every poll, not once: the file does not exist until
        # Calamares creates it.
        cala_log() {
            local f
            for f in /root/.cache/calamares/session.log \
                     /home/installer/.cache/calamares/session.log \
                     /tmp/kiosk-session.log; do
                [ -s "$f" ] && { echo "$f"; return 0; }
            done
            return 1
        }
        started_emitted=""
        bootloader_seen=""
        outcome=""

        dump_diagnostics() {
            {
                echo "--- /tmp/kiosk-session.log ---"
                cat /tmp/kiosk-session.log 2>/dev/null
                echo "--- startx log (tail) ---"
                tail -30 /tmp/startx.log 2>/dev/null
                _cl="$(cala_log)" || _cl=""
                if [ -n "$_cl" ]; then
                    echo "--- calamares session log: $_cl (tail) ---"
                    tail -60 "$_cl" 2>/dev/null
                else
                    echo "--- NO calamares session log found in any known location ---"
                    echo "    looked in /root/.cache, /home/installer/.cache, /tmp/kiosk-session.log"
                fi
                echo "--- Xorg log errors ---"
                grep -i "(EE)\|fatal" /home/installer/.local/share/xorg/Xorg.0.log /var/log/Xorg.0.log 2>/dev/null | tail -15
                echo "--- end diagnostics ---"
            } > "$SERIAL" 2>/dev/null || true
        }

        # 2700s ceiling: an unaccelerated TCG install in CI is far slower than
        # the ~8 min it takes with KVM.
        for _ in $(seq 1 1350); do
            CL="$(cala_log)" || CL=/dev/null
            if [ -z "$started_emitted" ] \
               && grep -qE 'Starting job|Running jobs|Installation starting' "$CL" 2>/dev/null; then
                emit "install-started"
                started_emitted=1
            fi

            # FAILURE comes from the log. These strings are real — taken from
            # `strings` on the shipped libcalamares.so.3.3.8 and the finished
            # viewmodule — and Calamares logs them via Q_FUNC_INFO like every
            # other cDebug site.
            if grep -qiE 'Job failed \(|External command failed|onInstallationFailed|installation-failed' \
                 "$CL" 2>/dev/null; then
                outcome="failed"
            fi

            # SUCCESS does NOT come from the log, because no string in
            # Calamares 3.3 reliably means "the install finished". The
            # previous attempt used JobThread::finalize() and was badly wrong:
            # it fires near the START of the run. A harness trusting it powered
            # a VM off at 3%, mid "Creating new root partition", and then
            # correctly reported the half-built disk as NOT BOOTABLE — making a
            # healthy ISO look broken.
            #
            # Observe the state instead. Calamares mounts the target at
            # /tmp/calamares-root-*; success is the bootloader actually being
            # on the target's ESP, and then the target being unmounted by the
            # umount module at the end of the sequence. That is the same
            # evidence verify-installed-disk.py checks, available from inside
            # the guest, and it cannot be invalidated by a wording change.
            if [ -z "$outcome" ]; then
                # Find the target by ASKING THE KERNEL, not by guessing a path.
                # A /tmp/calamares-root-* glob found nothing on a real install
                # that completed perfectly, so neither marker fired. The repo's
                # own calamares-fix-dev-mounts.sh has always read `mount` for
                # this; copying what demonstrably works beats a second guess.
                _t="$(mount 2>/dev/null | grep -i calamares \
                      | grep -E ' type (ext4|btrfs|xfs) ' | awk '{print $3}' | head -1)"
                # The ESP is whatever vfat is mounted under that target.
                _esp_mounted="$(mount 2>/dev/null | grep -E ' type vfat ' \
                                | awk '{print $3}' | grep -i calamares | head -1)"
                _esp="$_esp_mounted"
                [ -z "$_esp" ] && [ -n "$_t" ] && _esp="$_t/boot/efi"

                if [ -z "$bootloader_seen" ] && [ -n "$_esp" ] \
                   && find "$_esp" \( -iname 'grubx64.efi' -o -iname 'bootx64.efi' \) \
                           2>/dev/null | grep -q . ; then
                    bootloader_seen=1
                    emit "bootloader-installed"
                fi
                # Completion is the ESP being UNMOUNTED, not the target root
                # disappearing. Measured: Calamares unmounts the submounts
                # (/boot/efi, /run, /proc, /dev/pts, all exit 0) and then keeps
                # the root mounted while it sits on the finished page, so
                # "target is gone" is a condition that never arrives. The
                # install had completed perfectly and no marker fired.
                #
                # The ESP vanishing means the umount module ran, which is the
                # last exec step in settings.conf — and by then the bootloader
                # is already on it, which we checked above.
                if [ -n "$bootloader_seen" ] && [ -z "$_esp_mounted" ]; then
                    outcome="finished"
                fi
            fi

            if [ -n "$outcome" ]; then
                emit "install-$outcome"
                # The matched line, verbatim: these patterns were written
                # against Calamares 3.3 without a log in hand, so a run that
                # matches nothing still has to teach us the real phrasing.
                grep -iE 'Job failed \(|External command failed|onInstallationFailed|JobThread::finalize|The installation of .* is complete' \
                    "$CL" 2>/dev/null | tail -5 > "$SERIAL" 2>/dev/null || true
                [ "$outcome" = "failed" ] && dump_diagnostics
                exit 0
            fi

            if ! pgrep -x calamares > /dev/null 2>&1; then
                # Calamares gone without any outcome in the log. If the install
                # never started this is the old early-exit flake; if it had
                # started, it died mid-install, which is worse and distinct.
                if [ -n "$started_emitted" ]; then
                    emit "install-failed (calamares vanished mid-install)"
                else
                    emit "WARN calamares-exited-early"
                fi
                dump_diagnostics
                exit 0
            fi
            sleep 2
        done

        emit "install-outcome-unknown (timed out watching the installer)"
        # Say what the target looked like, so a wrong path announces itself
        # instead of silently producing no markers — which is exactly how the
        # previous version failed.
        {
            echo "--- mounts containing 'calamares' ---"
            mount 2>/dev/null | grep -i calamares || echo "    (none)"
            echo "--- bootloader_seen=${bootloader_seen:-no} ---"
        } > "$SERIAL" 2>/dev/null || true
        dump_diagnostics
        exit 0
    fi
    sleep 2
done

emit "FAIL calamares-timeout"
systemctl --failed --no-legend --plain > "$SERIAL" 2>/dev/null || true
exit 0
