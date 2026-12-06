# HDD Storage and Safe Removal

This document covers the Seagate HDD used by the Raspberry Pi projects.

## Current drive

- Device: `/dev/sda1`
- Filesystem: exFAT
- Label: `Seagate`
- UUID: `62A2-2E67`
- Mount point: `/mnt/sleep-monitor`
- Persistent mount: configured in `/etc/fstab`

The current `fstab` entry is:

```text
UUID=62A2-2E67 /mnt/sleep-monitor exfat defaults,nofail,x-systemd.automount,uid=1000,gid=1000,umask=022 0 0
```

## Safe HDD removal

Before disconnecting the USB cable:

1. Stop any running sleep-monitor process with `Ctrl+C`.
2. Move every terminal away from the HDD:

   ```bash
   cd ~
   ```

3. Flush pending writes:

   ```bash
   sync
   ```

4. Unmount the filesystem:

   ```bash
   sudo umount /mnt/sleep-monitor
   ```

5. Verify that it is no longer mounted:

   ```bash
   findmnt /mnt/sleep-monitor
   lsblk -f
   ```

   `/dev/sda1` should not show `/mnt/sleep-monitor` as its mount point.

6. Disconnect the HDD's USB cable only after the unmount succeeds.

Because the mount uses `x-systemd.automount`, avoid accessing
`/mnt/sleep-monitor` after unmounting and before disconnecting. Accessing that
path can cause systemd to mount the drive again.

## If the filesystem is busy

Do not unplug the drive. Check which process is using it:

```bash
sudo fuser -vm /mnt/sleep-monitor
```

Stop the listed application, close shells whose current directory is under
`/mnt/sleep-monitor`, and retry:

```bash
cd ~
sync
sudo umount /mnt/sleep-monitor
```

Do not use a lazy or forced unmount as the normal procedure while a camera
recording may still be writing.

## Reconnect the HDD

After reconnecting the USB cable, verify the device:

```bash
lsblk -f
```

Mount it using the configured `fstab` entry:

```bash
sudo systemctl daemon-reload
sudo mount -a
df -h /mnt/sleep-monitor
```

Confirm that the project directories are present:

```bash
ls -la /mnt/sleep-monitor
ls -la /mnt/sleep-monitor/motion
ls -la /mnt/sleep-monitor/timelapse
```

If the HDD repeatedly disconnects, use a powered USB hub or a separately
powered enclosure. The Raspberry Pi 3B+ may not provide enough USB power for
some HDDs.
